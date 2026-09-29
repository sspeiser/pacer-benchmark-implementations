package handlers

import (
	"database/sql"
	"encoding/csv"
	"fmt"
	"net/http"
	"strconv"

	"pacer/models"
	"pacer/services"
)

// RunOverviewParticipant is one row of the run overview's participant table.
type RunOverviewParticipant struct {
	FirstName   string
	LastName    string
	Email       string
	UnitsDone   int
	TotalUnits  int
	TestsPassed int
	TotalTests  int
	Failed      int
	NextUnit    string
	NextTest    string
	Status      string // "On track", "Behind" or "At risk"
}

// Name fills in first/last name, falling back to the email.
func (p *RunOverviewParticipant) Name() string {
	if p.FirstName != "" || p.LastName != "" {
		return p.FirstName + " " + p.LastName
	}
	return p.Email
}

// loadRunOverview loads exactly the participants enrolled in the given run,
// with their unit/test completion figures, failed test count, next due
// unit/test and overall status.
func loadRunOverview(db *sql.DB, course models.Course, runID int64) ([]RunOverviewParticipant, error) {
	var totalUnits, totalTests int
	db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&totalUnits)
	db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id = ?`, course.ID).Scan(&totalTests)

	rows, err := db.Query(`
		SELECT u.id, u.email, u.first_name, u.last_name, cu2.pace
		FROM course_run_enrollments cre
		JOIN users u ON u.id = cre.user_id
		JOIN course_users cu2 ON cu2.user_id = u.id AND cu2.course_id = ?
		WHERE cre.course_run_id = ?
		ORDER BY u.last_name, u.first_name, u.email`, course.ID, runID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	pc := services.NewProgressCalculator(db, course)
	var participants []RunOverviewParticipant
	for rows.Next() {
		var (
			userID int64
			pace   string
			p      RunOverviewParticipant
		)
		if err := rows.Scan(&userID, &p.Email, &p.FirstName, &p.LastName, &pace); err != nil {
			continue
		}
		p.TotalUnits = totalUnits
		p.TotalTests = totalTests

		db.QueryRow(`
			SELECT COUNT(*) FROM unit_progress up
			JOIN units u ON u.id = up.unit_id
			WHERE up.user_id = ? AND u.course_id = ? AND up.finished_at IS NOT NULL`,
			userID, course.ID).Scan(&p.UnitsDone)

		db.QueryRow(`
			SELECT COUNT(*) FROM test_results res
			JOIN test_registrations tr ON tr.id = res.test_registration_id
			JOIN tests t ON t.id = tr.test_id
			WHERE tr.user_id = ? AND t.course_id = ? AND res.passed = 1`,
			userID, course.ID).Scan(&p.TestsPassed)

		db.QueryRow(`
			SELECT COUNT(*) FROM test_results res
			JOIN test_registrations tr ON tr.id = res.test_registration_id
			JOIN tests t ON t.id = tr.test_id
			WHERE tr.user_id = ? AND t.course_id = ? AND res.passed = 0`,
			userID, course.ID).Scan(&p.Failed)

		db.QueryRow(`
			SELECT u.title FROM units u
			WHERE u.course_id = ? AND NOT EXISTS (
				SELECT 1 FROM unit_progress up
				WHERE up.unit_id = u.id AND up.user_id = ? AND up.finished_at IS NOT NULL)
			ORDER BY u.running_number ASC LIMIT 1`, course.ID, userID).Scan(&p.NextUnit)

		db.QueryRow(`
			SELECT t.title FROM tests t
			WHERE t.course_id = ? AND NOT EXISTS (
				SELECT 1 FROM test_registrations tr
				WHERE tr.test_id = t.id AND tr.user_id = ?)
			ORDER BY t.running_number ASC LIMIT 1`, course.ID, userID).Scan(&p.NextTest)

		status, _ := pc.ParticipantStatus(userID, pace)
		switch status {
		case services.ParticipantYellow:
			p.Status = "Behind"
		case services.ParticipantRed:
			p.Status = "At risk"
		default:
			p.Status = "On track"
		}

		participants = append(participants, p)
	}
	return participants, nil
}

// runInstructorName returns the run's assigned instructor's display name,
// or "" when no instructor is assigned (rendered as "Needs review").
func runInstructorName(db *sql.DB, run models.CourseRun) string {
	if !run.InstructorID.Valid {
		return ""
	}
	var name string
	if err := db.QueryRow(`
		SELECT COALESCE(NULLIF(TRIM(username), ''), email) FROM users WHERE id = ?`,
		run.InstructorID.Int64).Scan(&name); err != nil {
		return ""
	}
	return name
}

// runStatusLabel gives the badge key and text for a run's stored status.
func runStatusLabel(status string) (statusKey, label string) {
	if status == "" {
		status = "active"
	}
	switch status {
	case "completed":
		return "completed", "Completed"
	case "demo":
		return "demo", "Demo"
	default:
		return "active", "Active"
	}
}

// CourseRunOverview shows the run's own overview: exactly the participants
// enrolled in this run, with their completion figures and status.
func CourseRunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, idErr := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		if idErr != nil {
			http.NotFound(w, r)
			return
		}

		run, err := loadCourseRun(db, course.ID, runID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		participants, err := loadRunOverview(db, *course, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		if participants == nil {
			participants = []RunOverviewParticipant{}
		}

		statusKey, statusLabel := runStatusLabel(run.Status)

		// CSV export
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition",
				fmt.Sprintf(`attachment; filename="run_%s_participants.csv"`, runIDStr))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Name", "Email", "Units Done", "Total Units",
				"Tests Passed", "Total Tests", "Failed", "Next Unit", "Next Test", "Status"})
			for _, p := range participants {
				cw.Write([]string{
					p.Name(), p.Email,
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.TestsPassed), strconv.Itoa(p.TotalTests),
					strconv.Itoa(p.Failed), p.NextUnit, p.NextTest, p.Status,
				})
			}
			cw.Flush()
			return
		}

		tmpl.Render(w, "courses/courserun_overview.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Title":        run.Title,
				"RunID":        run.ID,
				"Instructor":   runInstructorName(db, run),
				"StatusKey":    statusKey,
				"StatusLabel":  statusLabel,
				"Participants": participants,
			},
		})
	}
}

// --- Run enrollments -------------------------------------------------------

// RunEnrolledMember is a participant currently enrolled in the run.
type RunEnrolledMember struct {
	EnrollmentID int64
	UserID       int64
	Username     string
	Email        string
}

// Text is the participant identifier used in the select options and rows.
func (m *RunEnrolledMember) Text() string {
	if m.Username != "" {
		return m.Username + " (" + m.Email + ")"
	}
	return m.Email
}

// RunEnrollCandidate is a course participant offered in the enroll select.
type RunEnrollCandidate struct {
	CourseUserID int64
	Text         string // "<username> (<email>)"
}

// CourseRunEnrollments shows the run's enrolled participants and the
// enroll/remove controls for them.
func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, idErr := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		if idErr != nil {
			http.NotFound(w, r)
			return
		}

		run, err := loadCourseRun(db, course.ID, runID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Enrolled in this run
		rows, err := db.Query(`
			SELECT cre.id, u.id, u.username, u.email
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.course_run_id = ?
			ORDER BY u.last_name COLLATE NOCASE, u.email`, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		members := []RunEnrolledMember{}
		for rows.Next() {
			var m RunEnrolledMember
			if err := rows.Scan(&m.EnrollmentID, &m.UserID, &m.Username, &m.Email); err == nil {
				members = append(members, m)
			}
		}
		rows.Close()

		// Course participants not yet in this run
		candRows, err := db.Query(`
			SELECT cu.id, u.username, u.email
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.is_participant = 1
			  AND NOT EXISTS (
				  SELECT 1 FROM course_run_enrollments cre
				  WHERE cre.course_run_id = ? AND cre.user_id = cu.user_id)
			ORDER BY u.last_name COLLATE NOCASE, u.email`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		candidates := []RunEnrollCandidate{}
		for candRows.Next() {
			var c RunEnrollCandidate
			var username, email string
			if err := candRows.Scan(&c.CourseUserID, &username, &email); err != nil {
				continue
			}
			if username != "" {
				c.Text = username + " (" + email + ")"
			} else {
				c.Text = email
			}
			candidates = append(candidates, c)
		}
		candRows.Close()

		tmpl.Render(w, "courses/courserun_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Title":      run.Title,
				"RunID":      run.ID,
				"Members":    members,
				"Candidates": candidates,
			},
		})
	}
}

// runParticipantLabel resolves the participant's username for flash messages,
// falling back to their email.
func runParticipantLabel(db *sql.DB, userID int64) string {
	var name string
	if err := db.QueryRow(`
		SELECT COALESCE(NULLIF(TRIM(username), ''), email) FROM users WHERE id = ?`,
		userID).Scan(&name); err != nil {
		return ""
	}
	return name
}

// CourseRunEnrollPost enrolls one course participant into the run.
func CourseRunEnrollPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		enrollBack := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/enrollments"

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		var run models.CourseRun
		if err := db.QueryRow(`SELECT id, title FROM course_runs WHERE id = ? AND course_id = ?`,
			runID, course.ID).Scan(&run.ID, &run.Title); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Course run not found."})
			http.Redirect(w, r, enrollBack, http.StatusFound)
			return
		}

		courseUserID, _ := strconv.ParseInt(r.FormValue("course_user_id"), 10, 64)
		var userID int64
		if err := db.QueryRow(`SELECT user_id FROM course_users WHERE id = ? AND course_id = ?`,
			courseUserID, course.ID).Scan(&userID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Unknown participant."})
			http.Redirect(w, r, enrollBack, http.StatusFound)
			return
		}

		if _, err := db.Exec(`
			INSERT INTO course_run_enrollments (user_id, course_run_id, sequence)
			VALUES (?, ?, 1)
			ON CONFLICT(user_id, course_run_id) DO NOTHING`, userID, runID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll participant."})
			http.Redirect(w, r, enrollBack, http.StatusFound)
			return
		}

		label := runParticipantLabel(db, userID)
		SetFlash(w, FlashMessage{Type: "success",
			Message: fmt.Sprintf("Enrolled %s in %s.", label, run.Title)})
		http.Redirect(w, r, enrollBack, http.StatusFound)
	}
}

// CourseRunUnenrollPost removes one participant from the run.
func CourseRunUnenrollPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		userIDStr := r.PathValue("userID")
		targetUserID, _ := strconv.ParseInt(userIDStr, 10, 64)
		enrollBack := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/enrollments"

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		var run models.CourseRun
		if err := db.QueryRow(`SELECT id, title FROM course_runs WHERE id = ? AND course_id = ?`,
			runID, course.ID).Scan(&run.ID, &run.Title); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Course run not found."})
			http.Redirect(w, r, enrollBack, http.StatusFound)
			return
		}

		label := runParticipantLabel(db, targetUserID)
		db.Exec(`DELETE FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			targetUserID, runID)

		SetFlash(w, FlashMessage{Type: "success",
			Message: fmt.Sprintf("Removed %s from %s.", label, run.Title)})
		http.Redirect(w, r, enrollBack, http.StatusFound)
	}
}
