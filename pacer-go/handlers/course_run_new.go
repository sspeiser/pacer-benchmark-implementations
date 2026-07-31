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

// crossRunTestStats returns (testsCompleted, testsFailed) for a user across all their enrollments in a course.
func crossRunTestStats(db *sql.DB, userID, courseID int64) (completed, failed int) {
	// Get unique test numbers the user has any result for across all runs of this course.
	rows, err := db.Query(`
		SELECT DISTINCT t.running_number FROM test_results tr
		JOIN test_registrations tr2 ON tr2.id = tr.test_registration_id
		JOIN tests t ON t.id = tr2.test_id
		WHERE tr2.user_id = ? AND t.course_id = ?`, userID, courseID)
	if err != nil || rows == nil {
		return 0, 0
	}
	defer rows.Close()

	var testNumbers []int
	for rows.Next() {
		var n int
		rows.Scan(&n)
		testNumbers = append(testNumbers, n)
	}

	completed = 0
	failed = 0
	for _, tn := range testNumbers {
		hasPass := false
		hasFail := false
		rows2, err2 := db.Query(`
			SELECT DISTINCT tr.passed FROM test_results tr
			JOIN test_registrations tr2 ON tr2.id = tr.test_registration_id
			JOIN tests t ON t.id = tr2.test_id
			WHERE tr2.user_id = ? AND t.course_id = ? AND t.running_number = ?
			  AND tr.passed IS NOT NULL`, userID, courseID, tn)
		if err2 != nil || rows2 == nil {
			continue
		}
		for rows2.Next() {
			var passed int
			rows2.Scan(&passed)
			if passed == 1 {
				hasPass = true
			} else {
				hasFail = true
			}
		}
		rows2.Close()
		if hasPass {
			completed++
		}
		if hasFail {
			failed++
		}
	}
	return completed, failed
}

// CourseRunOverview shows a single run's participants with cross-run aggregated stats.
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
			UnitsDone      int
			RunCount       int
			TestsCompleted int
			Failed         int
			NextUnit       string // "3" etc. or ""
			NextTest       string // "2" etc. or ""
			Status         string // GREEN/YELLOW/RED
			StatusLabel    string
		}

		rows, err := db.Query(`
			SELECT cre.user_id, u.username, u.email, COALESCE(cu.pace, 'normal'),
			       (SELECT COUNT(*) FROM course_run_enrollments cre2
			        JOIN course_runs cr2 ON cr2.id = cre2.course_run_id
			        WHERE cre2.user_id = u.id AND cr2.status != 'demo') AS run_count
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
			if err := rows.Scan(&p.UserID, &p.Username, &p.Email, &p.Pace, &p.RunCount); err != nil {
				continue
			}

			db.QueryRow(`
				SELECT COUNT(*) FROM unit_progress up
				JOIN units u ON u.id = up.unit_id
				WHERE up.user_id = ? AND u.course_id = ? AND up.finished_at IS NOT NULL`,
				p.UserID, course.ID).Scan(&p.UnitsDone)

			// Cross-run test stats (excludes demo run results by design of crossRunTestStats).
			p.TestsCompleted, p.Failed = crossRunTestStats(db, p.UserID, course.ID)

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
			cw.Write([]string{"Username", "Email", "Units Done", "Tests Completed", "Failed", "Next Unit", "Next Test", "Status"})
			for _, p := range participants {
				cw.Write([]string{
					p.Username, p.Email,
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TestsCompleted), strconv.Itoa(p.Failed),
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
				"RunTitle":     run.Title,
				"Run":          run,
				"Instructor":   getInstructorUsername(db, run.InstructorID),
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
