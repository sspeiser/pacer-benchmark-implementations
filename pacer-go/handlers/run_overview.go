package handlers

import (
	"database/sql"
	"encoding/csv"
	"fmt"
	"net/http"
	"strconv"

	"pacer/services"
)

// CourseRunParticipantRow bundles participant info for the run's overview.
type CourseRunParticipantRow struct {
	UserID      int64
	Username    string
	Email       string
	FirstName   string
	LastName    string
	Pace        string
	UnitsDone   int
	TotalUnits  int
	TestsDone   int
	TotalTests  int
	FailedTests int
	Status      string // GREEN, YELLOW, RED
}

// instructorAssignedActiveRuns returns IDs and titles of active course runs where the
// given user is the assigned instructor.
func instructorAssignedActiveRuns(db *sql.DB, courseID, userID int64) []struct{ ID int64; Title string } {
	rows, err := db.Query(
		`SELECT id, title FROM course_runs WHERE course_id = ? AND instructor_id = ? AND status = 'active' ORDER BY title`,
		courseID, userID,
	)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var runs []struct{ ID int64; Title string }
	for rows.Next() {
		var r struct{ ID int64; Title string }
		if err := rows.Scan(&r.ID, &r.Title); err != nil {
			continue
		}
		runs = append(runs, r)
	}
	return runs
}

// runStatusLabelFromRAG converts the internal RAG code to the display label.
func runStatusLabelFromRAG(status string) string {
	switch status {
	case "GREEN":
		return "On track"
	case "YELLOW":
		return "Behind"
	case "RED":
		return "At risk"
	default:
		return status
	}
}

// CourseRunOverview shows the overview page for a specific course run.
func CourseRunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Load instructor name if set
		var instructorName string
		if run.InstructorID != nil && *run.InstructorID > 0 {
			db.QueryRow(`SELECT username FROM users WHERE id = ?`, *run.InstructorID).Scan(&instructorName)
		}

		// Get total units count
		var totalUnits int
		db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&totalUnits)

		// Get total tests count
		var totalTests int
		db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id = ?`, course.ID).Scan(&totalTests)

		// Load participants enrolled in this run
		rows, err := db.Query(`
			SELECT u.id, u.username, u.email, u.first_name, u.last_name,
			       cu.pace
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			LEFT JOIN course_users cu ON cu.user_id = u.id AND cu.course_id = ?
			WHERE cre.course_run_id = ?
			ORDER BY u.email`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		pc := services.NewProgressCalculator(db, *course)
		var participants []CourseRunParticipantRow
		for rows.Next() {
			var p CourseRunParticipantRow
			var pace sql.NullString
			if err := rows.Scan(&p.UserID, &p.Username, &p.Email, &p.FirstName, &p.LastName,
				&pace); err != nil {
				continue
			}
			if pace.Valid {
				p.Pace = pace.String
			} else {
				p.Pace = "normal"
			}
			p.TotalUnits = totalUnits
			p.TotalTests = totalTests

			// Count completed units
			db.QueryRow(`
				SELECT COUNT(*) FROM unit_progress up
				JOIN units u ON u.id = up.unit_id
				WHERE up.user_id = ? AND u.course_id = ? AND up.finished_at IS NOT NULL`,
				p.UserID, course.ID).Scan(&p.UnitsDone)

			// Count completed tests (passed) and failed tests
			db.QueryRow(`
				SELECT COUNT(*) FROM test_results tr
				JOIN test_registrations reg ON reg.id = tr.test_registration_id
				WHERE reg.user_id = ? AND tr.passed = 1`,
				p.UserID).Scan(&p.TestsDone)

			db.QueryRow(`
				SELECT COUNT(*) FROM test_results tr
				JOIN test_registrations reg ON reg.id = tr.test_registration_id
				WHERE reg.user_id = ? AND tr.passed = 0`,
				p.UserID).Scan(&p.FailedTests)

			// Compute RAG status
			status, _ := pc.ParticipantStatus(p.UserID, p.Pace)
			p.Status = status

			participants = append(participants, p)
		}

		// Active runs for sidebar
		activeRuns := instructorAssignedActiveRuns(db, course.ID, user.ID)

		// CSV export
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="run_%d_participants.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Username", "Email", "First Name", "Last Name", "Pace", "Units Done", "Tests Done", "Failed Tests", "Status"})
			for _, p := range participants {
				cw.Write([]string{
					p.Username, p.Email, p.FirstName, p.LastName,
					p.Pace,
					strconv.Itoa(p.UnitsDone),
					strconv.Itoa(p.TestsDone),
					strconv.Itoa(p.FailedTests),
					runStatusLabelFromRAG(p.Status),
				})
			}
			cw.Flush()
			return
		}

		tmpl.Render(w, "courses/course_run_overview.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":            run,
				"InstructorName": instructorName,
				"Participants":   participants,
				"ActiveRuns":     activeRuns,
			},
		})
	}
}

// CourseRunEnrollments shows and manages enrollments for a specific course run.
func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Load enrolled participants (with their usernames and emails)
		rows, err := db.Query(`
			SELECT u.id, u.username, u.email,
			       cre.id
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.course_run_id = ?
			ORDER BY u.email`, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		type EnrollmentItem struct {
			UserID       int64
			Username     string
			Email        string
			EnrollmentID int64
		}
		var enrollments []EnrollmentItem
		if rows != nil {
			defer rows.Close()
			for rows.Next() {
				var ei EnrollmentItem
				rows.Scan(&ei.UserID, &ei.Username, &ei.Email, &ei.EnrollmentID)
				enrollments = append(enrollments, ei)
			}
		}

		// Load course participants NOT enrolled in this run (available for enrollment)
		canRows, err := db.Query(`
			SELECT u.id, u.username, u.email
			FROM users u
			JOIN course_users cu ON cu.user_id = u.id AND cu.course_id = ? AND cu.is_participant = 1
			WHERE u.id NOT IN (
				SELECT cre.user_id FROM course_run_enrollments cre WHERE cre.course_run_id = ?
			)
			ORDER BY u.email`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		type AvailableParticipant struct {
			UserID   int64
			Username string
			Email    string
		}
		var available []AvailableParticipant
		if canRows != nil {
			defer canRows.Close()
			for canRows.Next() {
				var ap AvailableParticipant
				canRows.Scan(&ap.UserID, &ap.Username, &ap.Email)
				available = append(available, ap)
			}
		}

		// Active runs for sidebar
		activeRuns := instructorAssignedActiveRuns(db, course.ID, user.ID)

		tmpl.Render(w, "courses/course_run_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":            run,
				"Enrollments":    enrollments,
				"AvailableUsers": available,
				"ActiveRuns":     activeRuns,
			},
		})
	}
}

// EnrollInCourseRun handles enrolling a participant into a specific course run.
func EnrollInCourseRun(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		courseUserIDStr := r.FormValue("course_user_id")
		if courseUserIDStr == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "Please select a participant.",})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		courseUserID, _ := strconv.ParseInt(courseUserIDStr, 10, 64)

		var username string
		err := db.QueryRow(`SELECT username FROM users WHERE id = ?`, courseUserID).Scan(&username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		var runTitle string
		err = db.QueryRow(`SELECT title FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(&runTitle)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		var nextSeq int
		db.QueryRow(`SELECT COALESCE(MAX(sequence), 0) + 1 FROM course_run_enrollments WHERE course_run_id = ?`, runID).Scan(&nextSeq)

		_, err = db.Exec(`
			INSERT INTO course_run_enrollments (user_id, course_run_id, sequence)
			VALUES (?, ?, ?)
			ON CONFLICT(user_id, course_run_id) DO NOTHING`,
			courseUserID, runID, nextSeq)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll participant."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, runTitle)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
	}
}

// RemoveFromCourseRun handles removing a participant from a specific course run.
func RemoveFromCourseRun(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		enrollmentIDStr := r.PathValue("enrollmentID")
		enrollmentID, _ := strconv.ParseInt(enrollmentIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		var userID int64
		var courseRunID int64
		err := db.QueryRow(`SELECT user_id, course_run_id FROM course_run_enrollments WHERE id = ?`, enrollmentID).Scan(&userID, &courseRunID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Enrollment not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		if courseRunID != runID {
			http.NotFound(w, r)
			return
		}

		var username string
		err = db.QueryRow(`SELECT username FROM users WHERE id = ?`, userID).Scan(&username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		var runTitle string
		err = db.QueryRow(`SELECT title FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(&runTitle)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		_, err = db.Exec(`DELETE FROM course_run_enrollments WHERE id = ?`, enrollmentID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not remove participant."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, runTitle)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
	}
}
