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
			UserID          int64
			Username        string
			Email           string
			Pace            string
			UnitsDone       int
			TestsPassed     int
			Failed          int
			CourseRunsCount int
			NextUnit        string // "3" etc. or ""
			NextTest        string // "2" etc. or ""
			Status          string // GREEN/YELLOW/RED
			StatusLabel     string
		}

		rows, err := db.Query(`
			SELECT cre.user_id, u.username, u.email, cu.pace, u.is_staff
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			LEFT JOIN course_users cu ON cu.user_id = cre.user_id AND cu.course_id = ?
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
			var isStaff int
			if err := rows.Scan(&p.UserID, &p.Username, &p.Email, &p.Pace, &isStaff); err != nil {
				continue
			}

			// Count how many course runs this participant is enrolled in (all runs)
			db.QueryRow(`
				SELECT COUNT(*) FROM course_run_enrollments cre2
				JOIN course_runs cr2 ON cr2.id = cre2.course_run_id
				WHERE cre2.user_id = ? AND cr2.course_id = ?`,
				p.UserID, course.ID).Scan(&p.CourseRunsCount)

			db.QueryRow(`
				SELECT COUNT(*) FROM unit_progress up
				JOIN units u ON u.id = up.unit_id
				WHERE up.user_id = ? AND u.course_id = ? AND up.finished_at IS NOT NULL`,
				p.UserID, course.ID).Scan(&p.UnitsDone)

			var passed, failed sql.NullInt64
			db.QueryRow(`
				SELECT COUNT(*) FILTER (WHERE res.passed = 1),
				       COUNT(*) FILTER (WHERE res.passed = 0)
				FROM test_registrations tr
				JOIN tests t ON t.id = tr.test_id
				LEFT JOIN test_results res ON res.test_registration_id = tr.id
				WHERE tr.user_id = ? AND t.course_id = ?`,
				p.UserID, course.ID).Scan(&passed, &failed)
			p.TestsPassed = int(passed.Int64)
			p.Failed = int(failed.Int64)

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
			cw.Write([]string{"Username", "Email", "Units Done", "Tests Passed", "Failed", "Next Unit", "Next Test", "Status"})
			for _, p := range participants {
				cw.Write([]string{
					p.Username, p.Email,
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TestsPassed), strconv.Itoa(p.Failed),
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

// CourseRunEnrollments shows the enroll/remove page for a single course run.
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

			moveUserIDStr := r.FormValue("remove_id")
			if moveUserIDStr != "" {
				moveUserID, _ := strconv.ParseInt(moveUserIDStr, 10, 64)
				var uname string
				db.QueryRow(`SELECT username FROM users WHERE id = ?`, moveUserID).Scan(&uname)
				if uname == "" {
					uname = fmt.Sprintf("user%d", moveUserID)
				}
				db.Exec(`DELETE FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
					moveUserID, runID)

				SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", uname, run.Title)})
				http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusSeeOther)
				return
			}

			targetRunIDStr := r.FormValue("target_run_id")
			userIDStr := r.FormValue("move_user_id")
			if targetRunIDStr != "" && userIDStr != "" {
				targetRunID, _ := strconv.ParseInt(targetRunIDStr, 10, 64)
				moveUserID, _ := strconv.ParseInt(userIDStr, 10, 64)
				if targetRunID > 0 && moveUserID > 0 && targetRunID != runID {
					// Verify target run belongs to same course
					var targetCourseID int64
					err = db.QueryRow(`SELECT course_id FROM course_runs WHERE id = ?`, targetRunID).Scan(&targetCourseID)
					if err == nil && targetCourseID == course.ID {
						// Move: enroll in target run, remove from current run
						db.Exec(`INSERT INTO course_run_enrollments (user_id, course_run_id) VALUES (?, ?)`,
							moveUserID, targetRunID)
						db.Exec(`DELETE FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
							moveUserID, runID)

						var uname string
						db.QueryRow(`SELECT username FROM users WHERE id = ?`, moveUserID).Scan(&uname)
						if uname == "" {
							uname = fmt.Sprintf("user%d", moveUserID)
						}
						var targetTitle string
						db.QueryRow(`SELECT title FROM course_runs WHERE id = ?`, targetRunID).Scan(&targetTitle)
						if targetTitle == "" {
							targetTitle = fmt.Sprintf("run %d", targetRunID)
						}
						SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s to %s.", uname, targetTitle)})
					} else {
						SetFlash(w, FlashMessage{Type: "error", Message: "Invalid course run for moving."})
					}
				}
				http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusSeeOther)
				return
			}

			courseUserIDStr := r.FormValue("course_user_id")
			if courseUserIDStr != "" {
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
			UserID   int64
			Username string
			Email    string
		}

		rows, err := db.Query(`
			SELECT cre.user_id, u.username, u.email
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.course_run_id = ?
			ORDER BY u.username ASC`, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var enrolled []participantItem
		for rows.Next() {
			var p participantItem
			rows.Scan(&p.UserID, &p.Username, &p.Email)
			enrolled = append(enrolled, p)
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
		// Load move candidates for each enrolled participant
		type moveCandidate struct {
			ID    int64
			Title string
		}
		var moves map[int64][]moveCandidate
		if len(enrolled) > 0 {
			moves = make(map[int64][]moveCandidate)
			for _, p := range enrolled {
				rows2, err := db.Query(`
					SELECT cr.id, cr.title FROM course_runs cr
					WHERE cr.course_id = ? AND cr.id != ?
					  AND cr.id NOT IN (SELECT cre2.course_run_id FROM course_run_enrollments cre2 WHERE cre2.user_id = ?)
					ORDER BY cr.start_date ASC`, course.ID, runID, p.UserID)
				if err == nil {
					defer rows2.Close()
					for rows2.Next() {
						var mc moveCandidate
						rows2.Scan(&mc.ID, &mc.Title)
						moves[p.UserID] = append(moves[p.UserID], mc)
					}
				}
			}
		}


		tmpl.Render(w, "courses/course_run_enrollments.html", PageData{
			User:           user,
			Course:         course,
			CourseUser:     cu,
			Flash:          flash,
			ActiveTab:      "instructor",
			InstructorRuns: getInstructorActiveRuns(db, user.ID),
			Data: map[string]any{
				"RunTitle":     run.Title,
				"Run":          run,
				"Instructor":   getInstructorUsername(db, run.InstructorID),
				"Enrolled":     enrolled,
				"Candidates":   candidates,
				"CourseRuns":   getCourseRunsForCourse(db, course.ID),
				"Moves":        moves,
				"CoursesCount": func() map[int64]int {
					ids := make([]int64, len(enrolled))
					for i, p := range enrolled { ids[i] = p.UserID }
					return countCourseRunsIDs(db, course.ID, ids)
				}(),
			},
		})
	}
}


// courseRunOption represents a candidate run for the move dropdown.
type courseRunOption struct {
	ID    int64
	Title string
}

// getCourseRunsForCourse returns all runs of a course that are not Demo.
func getCourseRunsForCourse(db *sql.DB, courseID int64) []courseRunOption {
	rows, err := db.Query(`SELECT id, title FROM course_runs WHERE course_id = ? AND status != 'demo' ORDER BY start_date ASC`, courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()
	var runs []courseRunOption
	for rows.Next() {
		var r courseRunOption
		rows.Scan(&r.ID, &r.Title)
		runs = append(runs, r)
	}
	return runs
}
// countCourseRunsIDs returns the count of non-demo course runs for each userID.
func countCourseRunsIDs(db *sql.DB, courseID int64, ids []int64) map[int64]int {
	counts := make(map[int64]int)
	for _, uid := range ids {
		var c int
		db.QueryRow(`
			SELECT COUNT(*) FROM course_run_enrollments cre
			JOIN course_runs cr ON cr.id = cre.course_run_id
			WHERE cre.user_id = ? AND cr.course_id = ?`,
			uid, courseID).Scan(&c)
		counts[uid] = c
	}
	return counts
}
