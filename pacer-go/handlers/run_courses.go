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

type runParticipant struct {
	ID          int64
	UserID      int64
	Email       string
	Username    string
	FirstName   string
	LastName    string
	Pace        string
	UnitsDone   int
	TotalUnits  int
	TestsDone   int
	TotalTests  int
	Failed      int
	NextUnit    string
	NextTest    string
	StatusLabel string
}

type runEnrollmentRow struct {
	ID           int64
	UserID       int64
	CourseUserID int64
	Email        string
	Username     string
}

// CourseRunOverview shows the overview of a single course run.
func CourseRunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil || run == nil {
			http.NotFound(w, r)
			return
		}

		runTitle := run.Title
		if runTitle == "" {
			runTitle = "Unnamed Run"
		}

		instructorName := "Needs review"
		if run.InstructorID != nil && *run.InstructorID > 0 {
			var username string
			err = db.QueryRow("SELECT username FROM users WHERE id = ?", *run.InstructorID).Scan(&username)
			if err == nil {
				instructorName = username
			}
		}

		statusLabel := run.StatusLabel()

		var totalUnits, totalTests int
		db.QueryRow("SELECT COUNT(*) FROM units WHERE course_id = ?", course.ID).Scan(&totalUnits)
		db.QueryRow("SELECT COUNT(*) FROM tests WHERE course_id = ?", course.ID).Scan(&totalTests)

		participantsRows, err := db.Query(`
			SELECT cu.id, cre.user_id, u.email, u.username,
			       u.first_name, u.last_name, cu.pace
			FROM course_run_enrollments cre
			JOIN course_users cu ON cu.user_id = cre.user_id AND cu.course_id = ?
			JOIN users u ON u.id = cre.user_id
			WHERE cre.course_run_id = ?
			ORDER BY u.username`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer participantsRows.Close()

		var participants []runParticipant
		for participantsRows.Next() {
			var p runParticipant
			if err := participantsRows.Scan(
				&p.ID, &p.UserID, &p.Email, &p.Username,
				&p.FirstName, &p.LastName, &p.Pace); err != nil {
				continue
			}

			pc := services.NewProgressCalculator(db, *course)
			unitsWithStatus, _ := pc.ComputeUnitsWithStatus(p.UserID, p.Pace)
			testsWithStatus, _ := pc.ComputeTestsWithStatus(p.UserID, p.Pace)

			p.TotalUnits = totalUnits
			p.UnitsDone = 0
			for _, u := range unitsWithStatus {
				if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
					p.UnitsDone++
				} else if p.NextUnit == "" && (u.Status == services.StatusNotYetDue || u.Status == services.StatusInProgress) {
					p.NextUnit = u.Unit.Title
				}
			}

			p.TotalTests = totalTests
			p.TestsDone = 0
			p.Failed = 0
			for _, t := range testsWithStatus {
				if t.Status == services.StatusPassedOnTime || t.Status == services.StatusPassedLate {
					p.TestsDone++
				} else if t.Status == services.StatusFailed {
					p.Failed++
				}
				if (t.Status == services.StatusRegisteredNotGraded || t.Status == services.StatusNotYetDue) && p.NextTest == "" {
					p.NextTest = t.Test.Title
				}
			}

			status, _ := pc.ParticipantStatus(p.UserID, p.Pace)
			switch status {
			case "GREEN":
				p.StatusLabel = "On track"
			case "YELLOW":
				p.StatusLabel = "At risk"
			default:
				p.StatusLabel = "Behind"
			}

			participants = append(participants, p)
		}

		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="run_overview_%d.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Email", "Username", "Units Done/Total Units", "Tests Done/Total Tests", "Failed", "Next Unit", "Next Test", "Status"})
			for _, p := range participants {
				cw.Write([]string{
					p.Email,
					p.Username,
					fmt.Sprintf("%d/%d", p.UnitsDone, p.TotalUnits),
					fmt.Sprintf("%d/%d", p.TestsDone, p.TotalTests),
					strconv.Itoa(p.Failed),
					p.NextUnit,
					p.NextTest,
					p.StatusLabel,
				})
			}
			cw.Flush()
			return
		}

	data := setupInstructorSidebarData(db, slug, user, map[string]any{
				"Run":            run,
				"RunTitle":       runTitle,
				"InstructorName": instructorName,
				"StatusLabel":    statusLabel,
				"Participants":   participants,
			})

		tmpl.Render(w, "courses/run_overview.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: data,
		})
	}
}

// RunEnrollmentsManage shows the enrollments page for a course run.
func RunEnrollmentsManage(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil || run == nil {
			http.NotFound(w, r)
			return
		}

		runTitle := run.Title
		if runTitle == "" {
			runTitle = "Unnamed Run"
		}

		// Load currently enrolled participants
		enrolledRows, err := db.Query(`
			SELECT cre.id, cre.user_id, u.email, u.username
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.course_run_id = ?
			ORDER BY u.username`, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer enrolledRows.Close()

		var enrolled []runEnrollmentRow
		for enrolledRows.Next() {
			var er runEnrollmentRow
			enrolledRows.Scan(&er.ID, &er.UserID, &er.Email, &er.Username)
			enrolled = append(enrolled, er)
		}

		// Load course participants NOT already enrolled in this run (for the select)
		type userWithCourseUser struct {
			User models.User
			CU   int64 // course_user id
		}

		var allParticipants []userWithCourseUser
		courseUsersRows, err := db.Query(`SELECT cu.user_id, u.email, u.username FROM course_users cu JOIN users u ON u.id = cu.user_id WHERE cu.course_id = ? AND cu.is_participant = 1`, course.ID)
		if err == nil {
			defer courseUsersRows.Close()
			for courseUsersRows.Next() {
				var row userWithCourseUser
				if err := courseUsersRows.Scan(&row.User.ID, &row.User.Email, &row.User.Username); err == nil {
					row.CU = 0 // not needed for display select
					allParticipants = append(allParticipants, row)
				}
			}
		}

		// Build set of enrolled user IDs for filtering
		enrolledUserIDs := make(map[int64]bool)
		for _, e := range enrolled {
			enrolledUserIDs[e.UserID] = true
		}

		var available []userWithCourseUser
		for _, up := range allParticipants {
			if !enrolledUserIDs[up.User.ID] {
				available = append(available, up)
			}
		}

	data := setupInstructorSidebarData(db, slug, user, map[string]any{
				"Run":          &run,
				"RunTitle":     runTitle,
				"Enrolled":     enrolled,
				"AvailableForEnroll": available,
			})

		tmpl.Render(w, "courses/run_enrollments.html", PageData{
			User:         user,
			Course:       course,
			CourseUser:   cu,
			Flash:        flash,
			ActiveTab:    "instructor",
			Data: data,
		})
	}
}

// RunEnrollmentAdd adds a participant to a course run.
func RunEnrollmentAdd(db *sql.DB) http.HandlerFunc {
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
		targetUserID, _ := strconv.ParseInt(r.FormValue("course_user_id"), 10, 64)
		if targetUserID == 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid participant."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusFound)
			return
		}

		var title string
		err := db.QueryRow("SELECT title FROM course_runs WHERE id = ? AND course_id = ?", runID, course.ID).Scan(&title)
		if err != nil || title == "" {
			title = "Unknown Run"
		}

		// Verify the target is a participant in this course
		var courseId int64
		err = db.QueryRow("SELECT course_id FROM course_users WHERE user_id = ? AND is_participant = 1", targetUserID).Scan(&courseId)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusFound)
			return
		}

		var username string
		db.QueryRow("SELECT username FROM users WHERE id = ?", targetUserID).Scan(&username)

		_, err = db.Exec(`INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id) VALUES (?, ?)`, targetUserID, runID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll participant."})
		} else {
			SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, title)})
		}

		http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusFound)
	}
}

// RunEnrollmentRemove removes a participant from a course run.
func RunEnrollmentRemove(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		participantIDStr := r.PathValue("participantID")
		targetUserID, _ := strconv.ParseInt(participantIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		var title string
		err := db.QueryRow("SELECT title FROM course_runs WHERE id = ? AND course_id = ?", runID, course.ID).Scan(&title)
		if err != nil || title == "" {
			title = "Unknown Run"
		}

		var username string
		db.QueryRow("SELECT username FROM users WHERE id = ?", targetUserID).Scan(&username)

		db.Exec("DELETE FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?", runID, targetUserID)

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, title)})

		http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusFound)
	}
}

