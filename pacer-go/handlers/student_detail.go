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

// studentDetailStats holds the headline statistics shown on the student detail page.
type studentDetailStats struct {
	RunCount              int
	UnitsDone             int
	TotalUnits            int
	TestsDone             int
	TotalTests            int
	TestFailures          int
	OpenFailures          *int // nil if no next test
	DaysSinceLastAttended *int // nil if never attended
	HasFutureRegistration bool
	NextTestTitle         string
	Pace                  string
	StatusLabel           string
}

// courseRunEnrollmentData holds information about one course run the student is enrolled in.
type courseRunEnrollmentData struct {
	ID       int64
	Title    string
	StartDate string
	EndDate  string
	Status   string
	Sequence int
}

// unitProgressRow shows one unit's progress state for the student.
type unitProgressRow struct {
	UnitNumber  int
	Title       string
	Status      string // "finished" or "in progress"
	FinishedAt  *time.Time
}

// testSittingResult holds one registration with its result (if any).
type testSittingResult struct {
	TestNumber         int
	TestTitle          string
	TestDate           time.Time
	AttendedLabel      string // "yes", "no", or empty if awaiting
	ScoreLabel         string // percentage string or empty
	StatusLabel        string // "passed", "failed", "awaiting", or empty
	Notes              string
}

// StudentDetail shows the read-only student detail page.
func StudentDetail(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	berlin, _ := time.LoadLocation("Europe/Berlin")

	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		targetUserIDStr := r.PathValue("id")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		targetUserID, err := strconv.ParseInt(targetUserIDStr, 10, 64)
		if err != nil || targetUserID <= 0 {
			http.NotFound(w, r)
			return
		}

		// Load the target student
		var student models.User
		err = db.QueryRow(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name
			FROM users u
			JOIN course_users cu ON cu.user_id = u.id
			WHERE u.id = ? AND cu.course_id = ? AND cu.is_participant = 1`,
			targetUserID, course.ID).Scan(
			&student.ID, &student.Email, &student.Username,
			&student.FirstName, &student.LastName,
		)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Load student's pace from course_users
		var pace string
		err = db.QueryRow(`SELECT COALESCE(pace, 'normal') FROM course_users WHERE user_id = ? AND course_id = ?`,
			targetUserID, course.ID).Scan(&pace)
		if err != nil {
			pace = "normal"
		}

		// --- Statistics ---
		stats := computeStudentStats(db, *course, targetUserID, pace, berlin)

		// --- Course runs ---
		courseRuns := loadCourseRunEnrollments(db, course.ID, targetUserID)

		// --- Unit progress ---
		unitProgress := loadUnitProgressForStudent(db, *course, targetUserID, pace)

		// --- Test history (all registrations with results if available) ---
		testHistory := loadTestHistoryForStudent(db, course.ID, targetUserID)

		tmpl.Render(w, "courses/student_detail.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Student":      student,
				"Stats":        stats,
				"CourseRuns":   courseRuns,
				"UnitProgress": unitProgress,
				"TestHistory":  testHistory,
			},
		})
	}
}

// computeStudentStats calculates headline statistics for the student detail page.
func computeStudentStats(db *sql.DB, course models.Course, userID int64, pace string, loc *time.Location) studentDetailStats {
	var s studentDetailStats

	// Pace and status from course_users
	s.Pace = pace

	// Participant status
	pc := services.NewProgressCalculator(db, course)
	status, _ := pc.ParticipantStatus(userID, pace)
	switch status {
	case services.ParticipantYellow:
		s.StatusLabel = "Behind"
	case services.ParticipantRed:
		s.StatusLabel = "At risk"
	default:
		s.StatusLabel = "On track"
	}

	// Course runs count (excluding demo)
	db.QueryRow(`
		SELECT COUNT(*) FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'demo'`,
		userID, course.ID).Scan(&s.RunCount)

	// Units done and total
	units, _ := pc.ComputeUnitsWithStatus(userID, pace)
	s.TotalUnits = len(units)
	for _, u := range units {
		if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
			s.UnitsDone++
		}
	}

	// Tests done (passed) and total
	tests, _ := pc.ComputeTestsWithStatus(userID, pace)
	s.TotalTests = len(tests)
	for _, t := range tests {
		if t.Status == services.StatusPassedOnTime || t.Status == services.StatusPassedLate {
			s.TestsDone++
		}
	}

	// Total test failures (all failed sittings ever)
	db.QueryRow(`
		SELECT COUNT(*) FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE tr.user_id = ? AND t.course_id = ?
		  AND res.attended = 1 AND res.passed = 0`,
		userID, course.ID).Scan(&s.TestFailures)

	// Next test (the first not-yet-passed test)
	nextTestID := nextNotYetPassedTestID(db, course.ID, userID)
	if nextTestID > 0 {
		db.QueryRow(`SELECT title FROM tests WHERE id = ?`, nextTestID).Scan(&s.NextTestTitle)

		// Open failures (failed sittings of next test only)
		var openFails int
		db.QueryRow(`
			SELECT COUNT(*) FROM test_results res
			JOIN test_registrations tr ON tr.id = res.test_registration_id
			WHERE tr.user_id = ? AND tr.test_id = ?
			  AND res.attended = 1 AND res.passed = 0`,
			userID, nextTestID).Scan(&openFails)
		s.OpenFailures = &openFails
	} else {
		s.NextTestTitle = ""
		s.OpenFailures = nil // no next test
	}

	// Days since last attended test
	now := time.Now().In(loc)
	var lastAttendedAt sql.NullTime
	db.QueryRow(`
		SELECT MAX(td.scheduled_at) FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN test_dates td ON td.id = tr.test_date_id
		WHERE tr.user_id = ? AND res.attended = 1`,
		userID).Scan(&lastAttendedAt)
	if lastAttendedAt.Valid {
		lastDate := lastAttendedAt.Time.In(loc)
		lastDayStart := time.Date(lastDate.Year(), lastDate.Month(), lastDate.Day(), 0, 0, 0, 0, loc)
		nowMidnight := time.Date(now.Year(), now.Month(), now.Day(), 0, 0, 0, 0, loc)
		daysDiff := int(nowMidnight.Sub(lastDayStart).Hours() / 24)
		s.DaysSinceLastAttended = &daysDiff
	} else {
		s.DaysSinceLastAttended = nil
	}

	// Has future registration
	var hasFuture int
	db.QueryRow(`
		SELECT COUNT(*) FROM test_registrations tr
		JOIN test_dates td ON td.id = tr.test_date_id
		WHERE tr.user_id = ? AND td.scheduled_at > ?`,
		userID, now).Scan(&hasFuture)
	s.HasFutureRegistration = hasFuture > 0

	return s
}

// loadCourseRunEnrollments returns the course runs a student is enrolled in.
func loadCourseRunEnrollments(db *sql.DB, courseID, userID int64) []courseRunEnrollmentData {
	rows, err := db.Query(`
		SELECT cr.id, cr.title, cr.start_date, cr.end_date, cr.status, cre.sequence
		FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		WHERE cre.user_id = ? AND cr.course_id = ?
		ORDER BY cre.sequence ASC`, userID, courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var result []courseRunEnrollmentData
	for rows.Next() {
		var cr courseRunEnrollmentData
		rows.Scan(&cr.ID, &cr.Title, &cr.StartDate, &cr.EndDate, &cr.Status, &cr.Sequence)
		result = append(result, cr)
	}
	return result
}

// loadUnitProgressForStudent returns the unit progress rows for a student.
func loadUnitProgressForStudent(db *sql.DB, course models.Course, userID int64, pace string) []unitProgressRow {
	pc := services.NewProgressCalculator(db, course)
	unitsWithStatus, err := pc.ComputeUnitsWithStatus(userID, pace)
	if err != nil {
		return nil
	}

	var finishedUnits []unitProgressRow
	var inProgressUnits []unitProgressRow

	for _, u := range unitsWithStatus {
		row := unitProgressRow{
			UnitNumber:  u.Unit.RunningNumber,
			Title:       u.Unit.Title,
		}

		if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
			if u.Progress != nil && u.Progress.FinishedAt != nil {
				row.FinishedAt = u.Progress.FinishedAt
			}
			row.Status = "finished"
			finishedUnits = append(finishedUnits, row)
		} else if u.Status == services.StatusInProgress || u.Status == services.StatusBehind {
			row.Status = "in progress"
			inProgressUnits = append(inProgressUnits, row)
		}
		// Not started / not yet due units are omitted - only showing finished and in progress
	}

	// Return finished first, then in progress
	result := make([]unitProgressRow, 0, len(finishedUnits)+len(inProgressUnits))
	result = append(result, finishedUnits...)
	result = append(result, inProgressUnits...)
	return result
}

// loadTestHistoryForStudent returns all test registrations with their results.
func loadTestHistoryForStudent(db *sql.DB, courseID, userID int64) []testSittingResult {
	rows, err := db.Query(`
		SELECT t.running_number, t.title, td.scheduled_at,
		       res.attended, res.percentage, res.passed, res.notes
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		JOIN test_dates td ON td.id = tr.test_date_id
		LEFT JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND t.course_id = ?
		ORDER BY td.scheduled_at ASC, t.running_number ASC`, userID, courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var result []testSittingResult
	for rows.Next() {
		var s testSittingResult
		var attended sql.NullInt64
		var percentage sql.NullFloat64
		var passed sql.NullInt64
		var notes string
		var scheduledAt time.Time

		rows.Scan(&s.TestNumber, &s.TestTitle, &scheduledAt,
			&attended, &percentage, &passed, &notes)
		s.TestDate = scheduledAt
		s.Notes = notes

		if attended.Valid {
			// Result exists - fill in the values
			if attended.Int64 == 1 {
				s.AttendedLabel = "yes"
			} else {
				s.AttendedLabel = "no"
			}
			if percentage.Valid {
				s.ScoreLabel = fmt.Sprintf("%.0f", percentage.Float64)
			}
			if passed.Valid {
				if passed.Int64 == 1 {
					s.StatusLabel = "passed"
				} else {
					s.StatusLabel = "failed"
				}
			}
		} else {
			// No result recorded
			s.StatusLabel = "awaiting"
		}

		result = append(result, s)
	}
	return result
}
