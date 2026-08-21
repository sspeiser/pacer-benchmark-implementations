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

// StudentRunRow is one course run the student is enrolled in, with their
// sequence in it.
type StudentRunRow struct {
	Title     string
	StartDate string
	EndDate   string
	Status    string
	Sequence  int
}

// StudentUnitRow is one of the student's started units: finished (with its
// finish date) or still in progress.
type StudentUnitRow struct {
	Label      string // "Unit N: Title"
	Status     string // "Finished" or "In progress"
	FinishedAt string // finish date, when finished
}

// StudentSittingRow is one test registration (sitting) with its recorded
// result, if any. A sitting with no recorded result reads as awaiting.
type StudentSittingRow struct {
	Label    string // "Test N: Title"
	Date     string // scheduled test date
	Attended string // "Yes", "No" or "Awaiting"
	Score    string // percentage as recorded
	Passed   string // "Passed", "Failed" or "Awaiting"
	Notes    string
}

// StudentStatistics holds the headline figures for the detail page, computed
// over the student's whole history exactly as the run overview computes them.
type StudentStatistics struct {
	CourseRuns          int
	UnitsDone           int
	TotalUnits          int
	TestsDone           int
	TotalTests          int
	Failed              int
	HasOpenFailed       bool
	OpenFailed          int
	HasAttended         bool
	LastAttendedDaysAgo int
	RegisteredAhead     bool
	HasNextTest         bool
	NextTest            string
	Pace                string
	StatusLabel         string
}

// loadStudentStatistics computes the student's headline figures over their
// whole history in the course, the same way loadRunParticipants does.
func loadStudentStatistics(db *sql.DB, course *models.Course, userID int64, pace string) StudentStatistics {
	var s StudentStatistics

	// Course runs, excluding Demo runs so the figure matches the run overview.
	db.QueryRow(`
		SELECT COUNT(*)
		FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		WHERE cre.user_id = ? AND cr.course_id = ? AND UPPER(cr.status) <> 'DEMO'`,
		userID, course.ID).Scan(&s.CourseRuns)

	db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&s.TotalUnits)
	db.QueryRow(`
		SELECT COUNT(*) FROM unit_progress up
		JOIN units u ON u.id = up.unit_id AND u.course_id = ?
		WHERE up.user_id = ? AND up.finished_at IS NOT NULL`,
		course.ID, userID).Scan(&s.UnitsDone)

	db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id = ?`, course.ID).Scan(&s.TotalTests)
	db.QueryRow(`
		SELECT COUNT(DISTINCT tr.test_id)
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id AND t.course_id = ?
		JOIN test_dates td ON td.id = tr.test_date_id
		JOIN course_runs cr ON cr.id = td.course_run_id
		JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND UPPER(cr.status) <> 'DEMO'`, course.ID, userID).Scan(&s.TestsDone)

	// Failed sittings by test: each attendance the student made that was
	// graded as failing.
	failedByTest := map[int64]int{}
	fRows, fErr := db.Query(`
		SELECT tr.test_id, COUNT(*)
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id AND t.course_id = ?
		JOIN test_dates td ON td.id = tr.test_date_id
		JOIN course_runs cr ON cr.id = td.course_run_id
		JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND UPPER(cr.status) <> 'DEMO' AND res.attended = 1 AND res.passed = 0
		GROUP BY tr.test_id`, course.ID, userID)
	if fErr == nil {
		for fRows.Next() {
			var testID int64
			var n int
			if fRows.Scan(&testID, &n) == nil {
				failedByTest[testID] = n
				s.Failed += n
			}
		}
		fRows.Close()
	}

	// Next test: earliest test without a passing result, with its open failures.
	var nextTestID int64
	var nextTestNum int
	var nextTestTitle string
	err := db.QueryRow(`
		SELECT t.id, t.running_number, t.title FROM tests t
		WHERE t.course_id = ?
		AND NOT EXISTS (
			SELECT 1 FROM test_registrations tr
			JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.user_id = ? AND tr.test_id = t.id AND res.passed = 1
		)
		ORDER BY t.running_number ASC LIMIT 1`, course.ID, userID).Scan(&nextTestID, &nextTestNum, &nextTestTitle)
	if err == nil {
		s.HasNextTest = true
		s.NextTest = fmt.Sprintf("Test %d: %s", nextTestNum, nextTestTitle)
		s.OpenFailed = failedByTest[nextTestID]
		s.HasOpenFailed = true
	}

	// Last attended test (a no-show does not count): whole days before it.
	var lastAttended sql.NullString
	db.QueryRow(`
		SELECT MAX(td.scheduled_at)
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id AND t.course_id = ?
		JOIN test_dates td ON td.id = tr.test_date_id
		JOIN course_runs cr ON cr.id = td.course_run_id
		JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND UPPER(cr.status) <> 'DEMO' AND res.attended = 1`,
		course.ID, userID).Scan(&lastAttended)
	if lastAttended.Valid {
		if t, ok := parseStoredTime(lastAttended.String); ok {
			s.HasAttended = true
			s.LastAttendedDaysAgo = wholeDaysSince(t, time.Now())
		}
	}

	// Registered ahead: at least one registration for a date still in the future.
	var aheadCount int
	db.QueryRow(`
		SELECT COUNT(*)
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id AND t.course_id = ?
		JOIN test_dates td ON td.id = tr.test_date_id
		WHERE tr.user_id = ? AND julianday(td.scheduled_at) > julianday('now')`,
		course.ID, userID).Scan(&aheadCount)
	s.RegisteredAhead = aheadCount > 0

	s.Pace = pace

	pc := services.NewProgressCalculator(db, *course)
	status, err := pc.ParticipantStatus(userID, pace)
	if err != nil {
		status = services.ParticipantGreen
	}
	s.StatusLabel = participantStatusLabel(status)
	return s
}

// loadStudentRuns lists the course runs the student is enrolled in (non-Demo),
// in start order, each with the student's sequence in it.
func loadStudentRuns(db *sql.DB, courseID, userID int64) []StudentRunRow {
	rows, err := db.Query(`
		SELECT cr.title, cr.start_date, cr.end_date, cr.status, cre.sequence
		FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		WHERE cre.user_id = ? AND cr.course_id = ? AND UPPER(cr.status) <> 'DEMO'
		ORDER BY cr.start_date ASC, cre.sequence ASC, cr.id ASC`, userID, courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var runs []StudentRunRow
	for rows.Next() {
		var r StudentRunRow
		if rows.Scan(&r.Title, &r.StartDate, &r.EndDate, &r.Status, &r.Sequence) == nil {
			runs = append(runs, r)
		}
	}
	return runs
}

// loadStudentUnits lists the student's started units in the course, split by
// finished (with finish date) and in progress.
func loadStudentUnits(db *sql.DB, courseID, userID int64) []StudentUnitRow {
	rows, err := db.Query(`
		SELECT u.running_number, u.title, up.started_at IS NULL, up.finished_at
		FROM unit_progress up
		JOIN units u ON u.id = up.unit_id AND u.course_id = ?
		WHERE up.user_id = ?
		ORDER BY u.running_number ASC`, courseID, userID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var units []StudentUnitRow
	for rows.Next() {
		var num int
		var title string
		var notStarted bool
		var finishedAt sql.NullString
		if rows.Scan(&num, &title, &notStarted, &finishedAt) != nil {
			continue
		}
		label := fmt.Sprintf("Unit %d: %s", num, title)
		if finishedAt.Valid {
			units = append(units, StudentUnitRow{
				Label:      label,
				Status:     "Finished",
				FinishedAt: formatDateValue(finishedAt.String),
			})
		} else if !notStarted {
			units = append(units, StudentUnitRow{Label: label, Status: "In progress"})
		}
	}
	return units
}

// loadStudentSittings lists the student's test sittings (one per registration)
// in date order, each with its recorded result when one exists.
func loadStudentSittings(db *sql.DB, courseID, userID int64) []StudentSittingRow {
	rows, err := db.Query(`
		SELECT t.running_number, t.title, td.scheduled_at,
		       res.attended, res.percentage, res.passed, res.notes
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id AND t.course_id = ?
		JOIN test_dates td ON td.id = tr.test_date_id
		LEFT JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ?
		ORDER BY td.scheduled_at ASC, t.running_number ASC`, courseID, userID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var sittings []StudentSittingRow
	for rows.Next() {
		var num int
		var title string
		var scheduledAt sql.NullString
		var attended sql.NullInt64
		var percentage sql.NullFloat64
		var passed sql.NullInt64
		var notes sql.NullString
		if rows.Scan(&num, &title, &scheduledAt, &attended, &percentage, &passed, &notes) != nil {
			continue
		}
		row := StudentSittingRow{
			Label: fmt.Sprintf("Test %d: %s", num, title),
			Date:  formatDateValue(scheduledAt.String),
		}
		if attended.Valid {
			if attended.Int64 == 1 {
				row.Attended = "Yes"
			} else {
				row.Attended = "No"
			}
			if percentage.Valid {
				row.Score = fmt.Sprintf("%g%%", percentage.Float64)
			} else {
				row.Score = "—"
			}
			if passed.Valid {
				if passed.Int64 == 1 {
					row.Passed = "Passed"
				} else {
					row.Passed = "Failed"
				}
			} else {
				row.Passed = "—"
			}
			row.Notes = notes.String
		} else {
			row.Attended = "Awaiting"
			row.Score = "—"
			row.Passed = "—"
			row.Notes = "Awaiting a result"
		}
		sittings = append(sittings, row)
	}
	return sittings
}

// formatDateValue trims a stored datetime/date to its date part for display.
func formatDateValue(stored string) string {
	if t, ok := parseStoredTime(stored); ok {
		berlin, _ := time.LoadLocation("Europe/Berlin")
		return t.In(berlin).Format("2006-01-02")
	}
	if stored == "" {
		return "—"
	}
	if len(stored) >= 10 {
		return stored[:10]
	}
	return stored
}

// StudentDetail shows a read-only detail page for one participant of the
// course: their statistics, the course runs they are enrolled in, their unit
// progress and their full test history. It changes nothing.
func StudentDetail(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		targetID, _ := strconv.ParseInt(r.PathValue("userID"), 10, 64)

		var (
			targetName, targetEmail string
			pace                    string
		)
		err := db.QueryRow(`
			SELECT COALESCE(NULLIF(u.username, ''), u.email), u.email, cu.pace
			FROM users u
			JOIN course_users cu ON cu.user_id = u.id AND cu.course_id = ?
			WHERE u.id = ? AND cu.is_participant = 1`, course.ID, targetID).
			Scan(&targetName, &targetEmail, &pace)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		tmpl.Render(w, "courses/student_detail.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: withMyRuns(db, user, course, map[string]any{
				"Name":       targetName,
				"Email":      targetEmail,
				"Statistics": loadStudentStatistics(db, course, targetID, pace),
				"Runs":       loadStudentRuns(db, course.ID, targetID),
				"Units":      loadStudentUnits(db, course.ID, targetID),
				"Sittings":   loadStudentSittings(db, course.ID, targetID),
			}),
		})
	}
}
