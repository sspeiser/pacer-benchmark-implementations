package handlers

import (
	"database/sql"
	"fmt"
	"net/http"
	"strconv"
	"time"

	"pacer/models"
	"pacer/services"
)

// studentStats holds the headline statistics for a participant.
type studentStats struct {
	RunCount              int
	UnitsDone             int
	TotalUnits            int
	TestsDone             int
	TotalTests            int
	TestFailures          int
	OpenFailures          *int
	DaysSinceLastAttended *int
	HasFutureRegistration bool
	StatusLabel           string
	StatusClass           string
	NextTestTitle         string
}

// enrolledRunInfo holds information about a run the student is enrolled in.
type enrolledRunInfo struct {
	Title    string
	Start    string
	End      string
	Status   string
	Sequence int
}

// unitProgressRow holds one row of unit progress for display.
type unitProgressRow struct {
	Number     int
	Title      string
	FinishedAt *time.Time
}

// testHistoryRow holds one row of test history (one registration).
type testHistoryRow struct {
	TestNumber int
	TestTitle  string
	TestDate   time.Time
	Attended   *bool
	Percentage *float64
	Passed     *bool
	Notes      string
}

// StudentDetailPage shows a read-only detail page for a single student,
// aggregating their whole history in the course.
func StudentDetailPage(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		userIDStr := r.PathValue("userID")
		targetUserID, _ := strconv.ParseInt(userIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Load the target student's details
		var student models.User
		err := db.QueryRow(`SELECT id, email, username FROM users WHERE id = ?`, targetUserID).Scan(
			&student.ID, &student.Email, &student.Username,
		)
		if err == sql.ErrNoRows {
			http.NotFound(w, r)
			return
		}
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		// Ensure the student is actually a participant of this course
		var cuPace string
		err = db.QueryRow(`SELECT COALESCE(pace, 'normal') FROM course_users WHERE user_id = ? AND course_id = ? AND is_participant = 1`,
			targetUserID, course.ID).Scan(&cuPace)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Build statistics using ProgressCalculator (same as run overview)
		pc := services.NewProgressCalculator(db, *course)

		stats := studentStats{}

		// Course runs count (excluding demo runs)
		db.QueryRow(`
			SELECT COUNT(*) FROM course_run_enrollments cre
			JOIN course_runs cr ON cr.id = cre.course_run_id
			WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'demo'`,
			targetUserID, course.ID).Scan(&stats.RunCount)

		// Units progress
		units, _ := pc.ComputeUnitsWithStatus(targetUserID, cuPace)
		stats.TotalUnits = len(units)
		for _, u := range units {
			if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
				stats.UnitsDone++
			}
		}

		// Tests progress
		tests, _ := pc.ComputeTestsWithStatus(targetUserID, cuPace)
		stats.TotalTests = len(tests)
		for _, t := range tests {
			passed := t.Status == services.StatusPassedOnTime || t.Status == services.StatusPassedLate
			if passed {
				stats.TestsDone++
			}
		}

		// Total test failures (attended and failed)
		db.QueryRow(`
			SELECT COUNT(*) FROM test_registrations tr
			JOIN test_results res ON res.test_registration_id = tr.id
			JOIN tests t ON t.id = tr.test_id
			WHERE tr.user_id = ? AND t.course_id = ?
			  AND res.attended = 1 AND res.passed = 0`,
			targetUserID, course.ID).Scan(&stats.TestFailures)

		// Next test: the lowest-numbered test with no passing result
		nextTestID := nextNotYetPassedTestID(db, course.ID, targetUserID)

		// Open failures: failed sittings of the next test
		if nextTestID != 0 {
			var openFailures int
			db.QueryRow(`
				SELECT COUNT(*) FROM test_registrations tr
				JOIN test_results res ON res.test_registration_id = tr.id
				WHERE tr.user_id = ? AND tr.test_id = ?
				  AND res.attended = 1 AND res.passed = 0`,
				targetUserID, nextTestID).Scan(&openFailures)
			stats.OpenFailures = &openFailures

			// Also load the next test title
			var nextTitle string
			err = db.QueryRow(`SELECT title FROM tests WHERE id = ?`, nextTestID).Scan(&nextTitle)
			if err == nil {
				stats.NextTestTitle = nextTitle
			}
		}

		// Days since last attended test
		var lastAttendedAt sql.NullTime
		err = db.QueryRow(`
			SELECT td.scheduled_at FROM test_registrations tr
			JOIN test_results res ON res.test_registration_id = tr.id
			JOIN test_dates td ON td.id = tr.test_date_id
			WHERE tr.user_id = ? AND res.attended = 1
			ORDER BY td.scheduled_at DESC LIMIT 1`,
			targetUserID).Scan(&lastAttendedAt)
		if err == nil && lastAttendedAt.Valid {
			now := time.Now()
			berlin, _ := time.LoadLocation("Europe/Berlin")
			nowBerlin := now.In(berlin)
			lastBerlin := lastAttendedAt.Time.In(berlin)
			nowDay := time.Date(nowBerlin.Year(), nowBerlin.Month(), nowBerlin.Day(), 0, 0, 0, 0, berlin)
			lastDay := time.Date(lastBerlin.Year(), lastBerlin.Month(), lastBerlin.Day(), 0, 0, 0, 0, berlin)
			days := int(nowDay.Sub(lastDay).Hours() / 24)
			stats.DaysSinceLastAttended = &days
		}

		// Has future registration
		var futureCount int
		db.QueryRow(`
			SELECT COUNT(*) FROM test_registrations tr
			JOIN test_dates td ON td.id = tr.test_date_id
			WHERE tr.user_id = ? AND td.scheduled_at > CURRENT_TIMESTAMP`,
			targetUserID).Scan(&futureCount)
		stats.HasFutureRegistration = futureCount > 0

		// Overall status (RAG)
		status, _ := pc.ParticipantStatus(targetUserID, cuPace)
		stats.StatusLabel, stats.StatusClass = participantStatusBadge(status)

		// Load course runs the student is enrolled in
		runRows, err := db.Query(`
			SELECT cr.title, cr.start_date, cr.end_date, cr.status, cre.sequence
			FROM course_run_enrollments cre
			JOIN course_runs cr ON cr.id = cre.course_run_id
			WHERE cre.user_id = ? AND cr.course_id = ?
			ORDER BY cre.sequence ASC`, targetUserID, course.ID)
		var enrolledRuns []enrolledRunInfo
		if err == nil {
			for runRows.Next() {
				var r enrolledRunInfo
				runRows.Scan(&r.Title, &r.Start, &r.End, &r.Status, &r.Sequence)
				enrolledRuns = append(enrolledRuns, r)
			}
			runRows.Close()
		}

		// Load unit progress: finished and in-progress units
		unitRows, err := db.Query(`
			SELECT u.running_number, u.title, up.finished_at
			FROM unit_progress up
			JOIN units u ON u.id = up.unit_id
			WHERE up.user_id = ? AND u.course_id = ?
			ORDER BY u.running_number ASC`, targetUserID, course.ID)
		var unitFinished []unitProgressRow
		var unitInProgress []unitProgressRow
		if err == nil {
			for unitRows.Next() {
				var row unitProgressRow
				unitRows.Scan(&row.Number, &row.Title, &row.FinishedAt)
				if row.FinishedAt != nil {
					t := *row.FinishedAt
					row.FinishedAt = &t
					unitFinished = append(unitFinished, row)
				} else {
					unitInProgress = append(unitInProgress, row)
				}
			}
			unitRows.Close()
		}

		// Load full test history (all registrations)
		regRows, err := db.Query(`
			SELECT t.running_number, t.title, td.scheduled_at,
			       res.attended, res.percentage, res.passed, res.notes
			FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			JOIN test_dates td ON td.id = tr.test_date_id
			LEFT JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.user_id = ? AND t.course_id = ?
			ORDER BY td.scheduled_at ASC`, targetUserID, course.ID)
		var testHistory []testHistoryRow
		if err == nil {
			for regRows.Next() {
				var row testHistoryRow
				var attended sql.NullInt64
				var pct sql.NullFloat64
				var resPassed sql.NullInt64
				var notes sql.NullString
				regRows.Scan(&row.TestNumber, &row.TestTitle, &row.TestDate,
					&attended, &pct, &resPassed, &notes)
				if attended.Valid {
					a := attended.Int64 == 1
					row.Attended = &a
				}
				if pct.Valid {
					p := pct.Float64
					row.Percentage = &p
				}
				if resPassed.Valid {
					f := resPassed.Int64 == 1
					row.Passed = &f
				}
				row.Notes = notes.String
				testHistory = append(testHistory, row)
			}
			regRows.Close()
		}

		tmpl.Render(w, "courses/student_detail.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Student":      &student,
				"Stats":        &stats,
				"EnrolledRuns": enrolledRuns,
				"UnitFinished": unitFinished,
				"UnitInProg":   unitInProgress,
				"TestHistory":  testHistory,
				"Pace":         cuPace,
			},
		})
	}
}
