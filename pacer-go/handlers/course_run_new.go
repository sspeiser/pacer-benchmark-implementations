package handlers

import (
	"database/sql"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"net/http"
	"strconv"

	"pacer/models"
	"pacer/services"
)

// targetRun is a lightweight run reference used for dropdown selects.
type targetRun struct {
	ID    int64
	Title string
}

// getInstructorActiveRuns returns active runs where the given user is either the
// explicitly assigned instructor (instructor_id) or an instructor of that course.
func getInstructorActiveRuns(db *sql.DB, instructorID int64) []models.CourseRun {
	rows, err := db.Query(`
		SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks, test_date_count,
		       enrollment_open, semester, study_program, course_level, instructor_id, status
		FROM course_runs WHERE status = 'active' AND (instructor_id = ? OR course_id IN (
			SELECT course_id FROM course_users WHERE user_id = ? AND is_instructor = 1))
		ORDER BY (semester = '' OR semester IS NULL) ASC, semester DESC`, instructorID, instructorID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var runs []models.CourseRun
	for rows.Next() {
		var r models.CourseRun
		var excludedJSON string
		var instrID sql.NullInt64
		if err := rows.Scan(
			&r.ID, &r.CourseID, &r.Title, &r.StartDate, &r.EndDate, &r.Weeks,
			&excludedJSON, &r.TestDateCount, &r.EnrollmentOpen,
			&r.Semester, &r.StudyProgram, &r.CourseLevel, &instrID, &r.Status,
		); err != nil {
			continue
		}
		json.Unmarshal([]byte(excludedJSON), &r.ExcludedWeeks)
		if instrID.Valid {
			r.InstructorID = &instrID.Int64
		}
		runs = append(runs, r)
	}
	return runs
}

// CourseRunOverview shows a single run's participants with stats scoped to that run.
func CourseRunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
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

		type participantRow struct {
			UserID         int64
			Username       string
			Email          string
			Pace           string
			CourseRuns     int
			UnitsDone      int
			TestsCompleted int
			TestsFailed    int
			NextUnit       string // "3" etc. or ""
			NextTest       string // "2" etc. or ""
			Status         string // GREEN/YELLOW/RED
			StatusLabel    string
		}

		rows, err := db.Query(`
			SELECT cre.user_id, u.username, u.email, cu.pace,
			       (SELECT COUNT(*) FROM course_run_enrollments cre2
			        JOIN course_runs cr2 ON cr2.id = cre2.course_run_id
			        WHERE cre2.user_id = cre.user_id AND cr2.status != 'demo') AS course_runs
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			JOIN course_users cu ON cu.user_id = cre.user_id AND cu.course_id = ?
			WHERE cre.course_run_id = ? AND u.is_staff = 0
			ORDER BY u.username ASC`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		pc := services.NewProgressCalculator(db, *course)
		var participants []participantRow

		for rows.Next() {
			var p participantRow
			if err := rows.Scan(&p.UserID, &p.Username, &p.Email, &p.Pace, &p.CourseRuns); err != nil {
				continue
			}

			db.QueryRow(`
				SELECT COUNT(*) FROM unit_progress up
				JOIN units u ON u.id = up.unit_id
				WHERE up.user_id = ? AND u.course_id = ? AND up.finished_at IS NOT NULL`,
				p.UserID, course.ID).Scan(&p.UnitsDone)

			// Cross-run test stats.
			p.TestsCompleted, p.TestsFailed = computeCrossRunTestStats(db, course.ID, p.UserID)

			status, _ := pc.ParticipantStatus(p.UserID, p.Pace)
			p.Status = status
			switch status {
			case services.ParticipantGreen:
				p.StatusLabel = "On track"
			case services.ParticipantYellow:
				p.StatusLabel = "Behind"
			default:
				p.StatusLabel = "At risk"
			}

			var nextUnitRN sql.NullInt64
			db.QueryRow(`
				SELECT u.running_number FROM units u
				LEFT JOIN unit_progress up ON up.unit_id = u.id AND up.user_id = ?
				WHERE u.course_id = ? AND up.finished_at IS NULL
				ORDER BY CASE WHEN up.started_at IS NOT NULL THEN 0 ELSE 1 END, u.running_number ASC LIMIT 1`,
				p.UserID, course.ID).Scan(&nextUnitRN)
			if nextUnitRN.Valid {
				p.NextUnit = strconv.Itoa(int(nextUnitRN.Int64))
			}

			var nextTestRN sql.NullInt64
			db.QueryRow(`
				SELECT t.running_number FROM tests t WHERE t.course_id = ?
				ORDER BY t.running_number ASC LIMIT 1`, course.ID).Scan(&nextTestRN)
			if nextTestRN.Valid {
				p.NextTest = strconv.Itoa(int(nextTestRN.Int64))
			}

			participants = append(participants, p)
		}

		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="run_%d_participants.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Username", "Email", "Units Done", "Tests Completed", "Tests Failed", "Next Unit", "Next Test", "Status"})
			for _, p := range participants {
				cw.Write([]string{
					p.Username, p.Email,
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TestsCompleted), strconv.Itoa(p.TestsFailed),
					p.NextUnit, p.NextTest, p.StatusLabel,
				})
			}
			cw.Flush()
			return
		}

		tmpl.Render(w, "courses/course_run_overview.html", PageData{
			User:           user,
			Course:         course,
			CourseUser:     cu,
			Flash:          flash,
			ActiveTab:      "instructor",
			InstructorRuns: getInstructorActiveRuns(db, user.ID),
			Data: map[string]any{
				"RunTitle":    run.Title,
				"Run":         run,
				"Instructor":  getInstructorUsername(db, run.InstructorID),
				"Participants": participants,
			},
		})
	}
}

// getInstructorUsername returns the username of an instructor by ID, or "Needs review" if unset.
func getInstructorUsername(db *sql.DB, id *int64) string {
	if id == nil || *id == 0 {
		return "Needs review"
	}
	var username string
	err := db.QueryRow(`SELECT username FROM users WHERE id = ?`, *id).Scan(&username)
	if err != nil {
		return "Needs review"
	}
	return username
}

// CourseRunEnrollments handles enrollments for a single course run (GET/POST).
func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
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

		if r.Method == http.MethodPost {
			if err := r.ParseForm(); err != nil {
				http.Error(w, "bad request", http.StatusBadRequest)
				return
			}

			// Move a participant to another run (checked first since remove_id is also submitted).
			if targetRunStr := r.FormValue("target_run_id"); targetRunStr != "" {
				targetID, _ := strconv.ParseInt(targetRunStr, 10, 64)
				if targetID > 0 && targetID != runID {
					// Verify target belongs to same course.
					var targetCourse int64
					db.QueryRow(`SELECT course_id FROM course_runs WHERE id = ?`, targetID).Scan(&targetCourse)
					if targetCourse == course.ID {
						// Find who is being moved (form uses remove_id as source participant).
						sourceIDStr := r.FormValue("remove_id")
						sourceID, _ := strconv.ParseInt(sourceIDStr, 10, 64)

						// Create enrollment in target run (never removes existing enrollments — a participant may be in multiple runs).
						db.Exec(`INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id) VALUES (?, ?)`,
							sourceID, targetID)

						var uname string
						db.QueryRow(`SELECT username FROM users WHERE id = ?`, sourceID).Scan(&uname)
						if uname == "" {
							uname = fmt.Sprintf("user%d", sourceID)
						}
						// Get target run title for the flash message.
						var targetTitle string
						db.QueryRow(`SELECT title FROM course_runs WHERE id = ?`, targetID).Scan(&targetTitle)
						if targetTitle == "" {
							targetTitle = fmt.Sprintf("run %d", targetID)
						}
						SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s to %s.", uname, targetTitle)})
					}
				}
			}

			// Remove a participant from this run.
			if removeIDStr := r.FormValue("remove_id"); removeIDStr != "" {
				removeID, _ := strconv.ParseInt(removeIDStr, 10, 64)
				var uname string
				db.QueryRow(`SELECT username FROM users WHERE id = ?`, removeID).Scan(&uname)
				if uname == "" {
					uname = fmt.Sprintf("user%d", removeID)
				}
				db.Exec(`DELETE FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
					removeID, runID)

				SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", uname, run.Title)})
				http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusSeeOther)
				return
			}

			// Enroll a new participant.
			if courseUserIDStr := r.FormValue("course_user_id"); courseUserIDStr != "" {
				courseUserID, _ := strconv.ParseInt(courseUserIDStr, 10, 64)
				if courseUserID > 0 {
					var isParticipant int
					db.QueryRow(`SELECT COUNT(*) FROM course_users WHERE user_id = ? AND course_id = ? AND is_participant = 1`,
						courseUserID, course.ID).Scan(&isParticipant)
					if isParticipant > 0 {
						db.Exec(`INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id) VALUES (?, ?)`,
							courseUserID, runID)

						var uname string
						db.QueryRow(`SELECT username FROM users WHERE id = ?`, courseUserID).Scan(&uname)
						if uname == "" {
							uname = fmt.Sprintf("user%d", courseUserID)
						}
						SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", uname, run.Title)})
					}
				}
				http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusSeeOther)
				return
			}
		}

		type participantItem struct {
			UserID           int64
			Username         string
			Email            string
			CourseRuns       int
			TargetRuns       []targetRun
			EnrolledRunIDs   map[int64]bool
		}

		// Load all other non-demo runs of this course (excluding current).
		var otherRuns []targetRun
		runRows, err := db.Query(`
			SELECT id, title FROM course_runs
			WHERE course_id = ? AND status != 'demo' AND id != ?
			ORDER BY start_date ASC`, course.ID, runID)
		if err == nil {
			defer runRows.Close()
			for runRows.Next() {
				var o targetRun
				runRows.Scan(&o.ID, &o.Title)
				otherRuns = append(otherRuns, o)
			}
		}

		rows, err := db.Query(`
			SELECT cre.user_id, u.username, u.email,
			       (SELECT COUNT(*) FROM course_run_enrollments cre2
			        JOIN course_runs cr2 ON cr2.id = cre2.course_run_id
			        WHERE cre2.user_id = cre.user_id AND cr2.status != 'demo') AS course_runs
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.course_run_id = ? AND u.is_staff = 0
			ORDER BY u.username ASC`, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var enrolled []participantItem
		for rows.Next() {
			var p participantItem
			p.EnrolledRunIDs = make(map[int64]bool)
			if err := rows.Scan(&p.UserID, &p.Username, &p.Email, &p.CourseRuns); err != nil {
				continue
			}
			enrolled = append(enrolled, p)
		}

		// Collect ALL enrolled run IDs (including demo) and compute target runs for each participant.
		for i := range enrolled {
			eidRows, _ := db.Query(`
				SELECT cr2.id FROM course_run_enrollments cre2
				JOIN course_runs cr2 ON cr2.id = cre2.course_run_id
				WHERE cre2.user_id = ?`, enrolled[i].UserID)
			if eidRows != nil {
				defer eidRows.Close()
				for eidRows.Next() {
					var rid int64
					eidRows.Scan(&rid)
					enrolled[i].EnrolledRunIDs[rid] = true
				}
			}

			// Filter: otherRuns minus already-enrolled runs.
			for _, o := range otherRuns {
				if !enrolled[i].EnrolledRunIDs[o.ID] {
					enrolled[i].TargetRuns = append(enrolled[i].TargetRuns, o)
				}
			}
		}

		type candidate struct {
			ID       int64
			Username string
			Email    string
		}

		candRows, err := db.Query(`
			SELECT cu.user_id, u.username, u.email
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.is_participant = 1
			  AND NOT EXISTS (SELECT 1 FROM course_run_enrollments cre2 WHERE cre2.user_id = cu.user_id AND cre2.course_run_id = ?)
			ORDER BY u.username ASC`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer candRows.Close()

		var candidates []candidate
		for candRows.Next() {
			var c candidate
			candRows.Scan(&c.ID, &c.Username, &c.Email)
			candidates = append(candidates, c)
		}

		tmpl.Render(w, "courses/course_run_enrollments.html", PageData{
			User:           user,
			Course:         course,
			CourseUser:     cu,
			Flash:          flash,
			ActiveTab:      "instructor",
			InstructorRuns: getInstructorActiveRuns(db, user.ID),
			Data: map[string]any{
				"RunTitle":   run.Title,
				"Run":        run,
				"Instructor": getInstructorUsername(db, run.InstructorID),
				"Enrolled":   enrolled,
				"Candidates": candidates,
			},
		})
	}
}
