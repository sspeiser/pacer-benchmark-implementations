package services

import (
	"database/sql"
	"fmt"
	"time"
)

// StudentDetail holds all data needed for a single-participant detail page.
type StudentDetail struct {
	User         StudentUser
	Stats        StudentStats
	CourseRuns   []CourseRunRow
	UnitProgress []UnitProgressRow
	TestHistory  []TestHistoryRow
}

// StudentUser is the minimal user subset used on participant views.
type StudentUser struct {
	ID          int64
	Email       string
	Username    string
	FirstName   string
	LastName    string
}

func (u *StudentUser) FullName() string {
	return u.FirstName + " " + u.LastName
}

// StudentStats contains headline statistics for a student across all course runs.
type StudentStats struct {
	RunCount          int
	UnitsDone         int
	TotalUnits        int
	TestsDone         int
	TotalTests        int
	TestFailures      int
	OpenFailures      int
	DaysSinceAttended int
	HasAttended       bool
	RegisteredAhead   bool
	NextTestID        int64
	NextTestTitle     string
	Pace              string
	PassRate          float64 // percentage 0-100
	OverallStatus     string
}

// CourseRunRow represents one course run the student is enrolled in.
type CourseRunRow struct {
	ID       int64
	Title    string
	StartDate *time.Time
	EndDate  *time.Time
	Status   string
	Sequence int
}

// UnitProgressRow shows progress for a single unit (finished or in-progress).
type UnitProgressRow struct {
	RunningNumber int
	Title         string
	Status        string // "Completed" or "In Progress"
	FinishedAt    *time.Time
}

// TestHistoryRow shows a single test registration with its result.
type TestHistoryRow struct {
	TestNumber  int
	Title       string
	Date        time.Time
	Attended    *bool
	ScorePct    *int64
	Passed      *bool
	Notes       sql.NullString
	Awaiting    bool
}

// FetchStudentDetail aggregates all data for the detail page.
func (calc *ProgressCalculator) FetchStudentDetail(userID int64) (*StudentDetail, error) {
	user, err := calc.fetchUser(userID)
	if err != nil {
		return nil, fmt.Errorf("user not found: %w", err)
	}

	var stats StudentStats
	calc.fetchStudentStats(userID, &stats)

	var courseRuns []CourseRunRow
	if courseRuns, err = calc.fetchCourseRuns(userID); err != nil {
		return nil, fmt.Errorf("fetching course runs: %w", err)
	}

	var unitProgress []UnitProgressRow
	if unitProgress, err = calc.fetchUnitProgress(userID); err != nil {
		return nil, fmt.Errorf("fetching unit progress: %w", err)
	}

	var testHistory []TestHistoryRow
	if testHistory, err = calc.fetchTestHistory(userID); err != nil {
		return nil, fmt.Errorf("fetching test history: %w", err)
	}

	return &StudentDetail{
		User:         user,
		Stats:        stats,
		CourseRuns:   courseRuns,
		UnitProgress: unitProgress,
		TestHistory:  testHistory,
	}, nil
}

// fetchUser loads the minimal user subset from the database.
func (calc *ProgressCalculator) fetchUser(userID int64) (StudentUser, error) {
	var u StudentUser
	err := calc.db.QueryRow(`
		SELECT id, email, username, first_name, last_name
		FROM users WHERE id = ?`, userID).Scan(
		&u.ID, &u.Email, &u.Username, &u.FirstName, &u.LastName,
	)
	return u, err
}

// fetchStudentStats computes headline figures for the student.
func (calc *ProgressCalculator) fetchStudentStats(userID int64, stats *StudentStats) {
	courseID := calc.course.ID

	// Pace from course_users table
	stats.Pace = "normal"
	_ = calc.db.QueryRow(
		`SELECT COALESCE(pace, 'normal') FROM course_users WHERE user_id = ? AND course_id = ?`,
		userID, courseID).Scan(&stats.Pace)

	// Run count (non-demo runs only)
	calc.db.QueryRow(`
		SELECT COUNT(*) FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'demo'`,
		userID, courseID).Scan(&stats.RunCount)

	// Unit progress (across ALL runs / overall lifetime, using existing ProgressCalculator methods)
	units, _ := calc.ComputeUnitsWithStatus(userID, stats.Pace)
	stats.TotalUnits = len(units)
	for _, u := range units {
		if u.Status == StatusCompleted || u.Status == StatusCompletedLate {
			stats.UnitsDone++
		}
	}

	tests, _ := calc.ComputeTestsWithStatus(userID, stats.Pace)
	stats.TotalTests = len(tests)
	for _, t := range tests {
		passed := t.Status == StatusPassedOnTime || t.Status == StatusPassedLate
		if passed {
			stats.TestsDone++
		}
	}

	// Next test and test metrics (lifetime figures)
	metrics, _ := calc.ComputeParticipantTestMetrics(userID)
	stats.TestFailures = metrics.TotalFailures
	stats.NextTestID = nextNotYetPassedTestIDQuery(calc.db, courseID, userID)
	if stats.NextTestID != 0 {
		stats.OpenFailures = metrics.FailuresByTest[stats.NextTestID]
		calc.db.QueryRow(`SELECT title FROM tests WHERE id = ?`, stats.NextTestID).Scan(&stats.NextTestTitle)
	}

	// Days since last attended and registered-ahead flag from metrics
	if metrics.LastAttended != nil {
		stats.HasAttended = true
		stats.DaysSinceAttended = int(time.Since(*metrics.LastAttended).Hours()) / 24
	}
	stats.RegisteredAhead = metrics.RegisteredAhead

	// Overall status from the participant-level calculation
	status, _ := calc.ParticipantStatus(userID, stats.Pace)
	switch status {
	case ParticipantGreen:
		stats.OverallStatus = "On Track"
	case ParticipantYellow:
		stats.OverallStatus = "At Risk"
	default:
		stats.OverallStatus = "Behind"
	}

	// Pass rate (total passed / total attempted * 100)
	passed, attempted := calc.fetchPassRate(userID)
	if attempted > 0 {
		stats.PassRate = float64(passed) * 100 / float64(attempted)
	}
}

// fetchPassRate returns (passedCount, attendedCount) using existing query patterns.
func (calc *ProgressCalculator) fetchPassRate(userID int64) (int, int) {
	var passed, attempted int
	calc.db.QueryRow(`
		SELECT
			COUNT(CASE WHEN res.passed = 1 THEN 1 END),
			COUNT(res.id)
		FROM test_registrations tr
		LEFT JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ?`, userID).Scan(&passed, &attempted)
	return passed, attempted
}

// fetchCourseRuns returns the list of course runs this participant is enrolled in.
func (calc *ProgressCalculator) fetchCourseRuns(userID int64) ([]CourseRunRow, error) {
	rows, err := calc.db.Query(`
		SELECT cr.id, cr.title, cr.start_date, cr.end_date, cr.status, cre.sequence
		FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'demo'
		ORDER BY cr.start_date ASC`, userID, calc.course.ID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var result []CourseRunRow
	for rows.Next() {
		var r CourseRunRow
		if err := rows.Scan(&r.ID, &r.Title, &r.StartDate, &r.EndDate, &r.Status, &r.Sequence); err != nil {
			return nil, err
		}
		result = append(result, r)
	}
	return result, rows.Err()
}

// fetchUnitProgress returns units marked as finished or in progress.
func (calc *ProgressCalculator) fetchUnitProgress(userID int64) ([]UnitProgressRow, error) {
	rows, err := calc.db.Query(`
		SELECT u.running_number, u.title, up.started_at, up.finished_at
		FROM units u
		JOIN unit_progress up ON up.unit_id = u.id
		WHERE u.course_id = ? AND up.user_id = ? AND (up.finished_at IS NOT NULL OR up.started_at IS NOT NULL)
		ORDER BY u.running_number ASC`, calc.course.ID, userID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var result []UnitProgressRow
	for rows.Next() {
		var r UnitProgressRow
		var startedAt, finishedAt sql.NullTime
		if err := rows.Scan(&r.RunningNumber, &r.Title, &startedAt, &finishedAt); err != nil {
			return nil, err
		}
		if finishedAt.Valid && !finishedAt.Time.IsZero() {
			r.Status = "Completed"
			r.FinishedAt = &finishedAt.Time
		} else if startedAt.Valid && !startedAt.Time.IsZero() {
			r.Status = "In Progress"
		}
		result = append(result, r)
	}
	return result, rows.Err()
}

// fetchTestHistory returns all test registrations for the student across all runs.
func (calc *ProgressCalculator) fetchTestHistory(userID int64) ([]TestHistoryRow, error) {
	rows, err := calc.db.Query(`
		SELECT t.running_number, t.title, td.scheduled_at, tr.id
		FROM test_registrations tr
		JOIN test_dates td ON td.id = tr.test_date_id
		JOIN tests t ON t.id = tr.test_id
		WHERE tr.user_id = ? AND t.course_id = ?
		ORDER BY td.scheduled_at ASC`, userID, calc.course.ID)
	if err != nil {
		return nil, fmt.Errorf("querying registrations: %w", err)
	}
	defer rows.Close()

	type regBase struct {
		TestNumber int
		Title      string
		Date       time.Time
		RegID      int64
	}
	var regs []regBase
	for rows.Next() {
		var r regBase
		if err := rows.Scan(&r.TestNumber, &r.Title, &r.Date, &r.RegID); err != nil {
			return nil, fmt.Errorf("scanning registration: %w", err)
		}
		regs = append(regs, r)
	}
	if err := rows.Err(); err != nil {
		return nil, fmt.Errorf("iterating registrations: %w", err)
	}

	var result []TestHistoryRow
	for i := range regs {
		var tr TestHistoryRow
		tr.TestNumber = regs[i].TestNumber
		tr.Title = regs[i].Title
		tr.Date = regs[i].Date

		var attended sql.NullInt64
		var scorePct sql.NullFloat64
		var passedNull sql.NullInt64
		var notes sql.NullString

		err := calc.db.QueryRow(`
			SELECT attended, percentage, passed, notes
			FROM test_results WHERE test_registration_id = ?`, regs[i].RegID).Scan(
			&attended, &scorePct, &passedNull, &notes)

		if err == nil {
			tr.Awaiting = false
			if attended.Valid && attended.Int64 != 0 {
				att := true
				tr.Attended = &att
			} else if attended.Valid {
				att := false
				tr.Attended = &att
			}
			if scorePct.Valid {
				val := int64(scorePct.Float64)
				tr.ScorePct = &val
			}
			if passedNull.Valid && passedNull.Int64 != 0 {
				p := true
				tr.Passed = &p
			} else if passedNull.Valid {
				p := false
				tr.Passed = &p
			}
			tr.Notes = notes
		} else {
			tr.Awaiting = true
		}

		result = append(result, tr)
	}

	return result, nil
}

// nextNotYetPassedTestIDQuery finds the first test (by running_number) the participant
// has not yet passed. Returns 0 if all tests are passed.
func nextNotYetPassedTestIDQuery(db *sql.DB, courseID, userID int64) int64 {
	// Find tests the user has already passed at least once and attended.
	passed := make(map[int64]bool)
	pRows, err := db.Query(`
		SELECT DISTINCT tr.test_id
		FROM test_registrations tr
		JOIN test_results res ON res.test_registration_id = tr.id
		JOIN tests t ON t.id = tr.test_id
		WHERE tr.user_id = ? AND t.course_id = ? AND res.attended = 1 AND res.passed = 1`,
		userID, courseID)
	if err == nil {
		for pRows.Next() {
			var id int64
			pRows.Scan(&id)
			passed[id] = true
		}
		pRows.Close()
	}

	tRows, err := db.Query(`SELECT id FROM tests WHERE course_id = ? ORDER BY running_number ASC`, courseID)
	if err != nil {
		return 0
	}
	defer tRows.Close()
	for tRows.Next() {
		var id int64
		tRows.Scan(&id)
		if !passed[id] {
			return id
		}
	}
	return 0
}
