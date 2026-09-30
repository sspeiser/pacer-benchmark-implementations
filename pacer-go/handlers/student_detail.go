package handlers

import (
	"database/sql"
	"net/http"
	"strconv"
	"time"

	"pacer/models"
	"pacer/services"
)

// participantStats computes, for one user of one course, the headline figures
// the run overview shows for that participant. All figures are course-scoped —
// they read the same regardless of which run's overview is open — and the
// read-only student detail page reuses them so both pages always agree.
func participantStats(db *sql.DB, course *models.Course, userID int64, pace string) RunParticipantRow {
	var p RunParticipantRow
	p.UserID = userID

	db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&p.TotalUnits)
	db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id = ?`, course.ID).Scan(&p.TotalTests)

	// Course runs count: how many runs of this course the participant is
	// enrolled in; reads the same regardless of which run's overview is
	// open. Demo-run enrollments never contribute to a real run's figures.
	db.QueryRow(`
		SELECT COUNT(*) FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		WHERE cre.user_id = ? AND cr.course_id = ?
		  AND COALESCE(cr.status, 'active') <> 'demo'`,
		userID, course.ID).Scan(&p.RunCount)

	db.QueryRow(`
		SELECT COUNT(*) FROM unit_progress up
		JOIN units u ON u.id = up.unit_id
		WHERE up.user_id = ? AND u.course_id = ? AND up.finished_at IS NOT NULL`,
		userID, course.ID).Scan(&p.UnitsDone)

	db.QueryRow(`
		SELECT COUNT(DISTINCT t.id)
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		JOIN test_results res ON res.test_registration_id = tr.id
		LEFT JOIN test_dates td ON td.id = tr.test_date_id
		LEFT JOIN course_runs cr ON cr.id = td.course_run_id
		WHERE tr.user_id = ? AND t.course_id = ?
		  AND COALESCE(cr.status, 'active') <> 'demo'`,
		userID, course.ID).Scan(&p.TestsDone)

	// Test failures: every sitting the student attended that was graded as
	// failing — failed twice counts twice, a failure later erased by a pass
	// still counts. Ungraded tests and recorded absences never count.
	db.QueryRow(`
		SELECT COUNT(*)
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		JOIN test_results res ON res.test_registration_id = tr.id
		LEFT JOIN test_dates td ON td.id = tr.test_date_id
		LEFT JOIN course_runs cr ON cr.id = td.course_run_id
		WHERE tr.user_id = ? AND t.course_id = ?
		  AND COALESCE(cr.status, 'active') <> 'demo'
		  AND res.attended = 1 AND res.passed = 0`,
		userID, course.ID).Scan(&p.TestsFailed)

	// Next test: the lowest-numbered test with no recorded passing result;
	// 0 when the student has passed every test.
	if err := db.QueryRow(`
		SELECT t.id FROM tests t
		WHERE t.course_id = ?
		  AND NOT EXISTS (
				SELECT 1 FROM test_registrations tr
				JOIN test_results res ON res.test_registration_id = tr.id
				LEFT JOIN test_dates td ON td.id = tr.test_date_id
				LEFT JOIN course_runs cr ON cr.id = td.course_run_id
				WHERE tr.user_id = ? AND tr.test_id = t.id AND res.attended = 1 AND res.passed = 1
				  AND COALESCE(cr.status, 'active') <> 'demo')
		ORDER BY t.running_number ASC LIMIT 1`,
		course.ID, userID).Scan(&p.NextTestID); err != nil {
		p.NextTestID = 0
	}

	// Open failures: failed sittings of the student's next test only.
	if p.NextTestID != 0 {
		db.QueryRow(`
			SELECT COUNT(*)
			FROM test_registrations tr
			JOIN test_results res ON res.test_registration_id = tr.id
			LEFT JOIN test_dates td ON td.id = tr.test_date_id
			LEFT JOIN course_runs cr ON cr.id = td.course_run_id
			WHERE tr.user_id = ? AND tr.test_id = ?
			  AND COALESCE(cr.status, 'active') <> 'demo'
			  AND res.attended = 1 AND res.passed = 0`,
			userID, p.NextTestID).Scan(&p.OpenFailures)
	}

	// Days since last attended: whole days since the most recent test the
	// student actually attended; unset when never attended.
	var lastAttended any
	db.QueryRow(`
		SELECT MAX(td.scheduled_at)
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		JOIN test_results res ON res.test_registration_id = tr.id
		JOIN test_dates td ON td.id = tr.test_date_id
		LEFT JOIN course_runs cr ON cr.id = td.course_run_id
		WHERE tr.user_id = ? AND t.course_id = ?
		  AND COALESCE(cr.status, 'active') <> 'demo'
		  AND res.attended = 1`,
		userID, course.ID).Scan(&lastAttended)
	if t, ok := parseAnyDate(lastAttended); ok {
		days := int64(time.Now().Sub(t) / (24 * time.Hour))
		if days < 0 {
			days = 0
		}
		p.DaysSinceLastAttended = sql.NullInt64{Int64: days, Valid: true}
	}

	// Registered ahead: any registration whose test date is still in the
	// future. Registrations for past dates do not count.
	aheadRows, err := db.Query(`
		SELECT td.scheduled_at
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		JOIN test_dates td ON td.id = tr.test_date_id
		LEFT JOIN course_runs cr ON cr.id = td.course_run_id
		WHERE tr.user_id = ? AND t.course_id = ?
		  AND COALESCE(cr.status, 'active') <> 'demo'`,
		userID, course.ID)
	if err == nil {
		now := time.Now()
		for aheadRows.Next() {
			var scheduled any
			if err := aheadRows.Scan(&scheduled); err == nil {
				if t, ok := parseAnyDate(scheduled); ok && now.Before(t) {
					p.RegisteredAhead = true
					break
				}
			}
		}
		aheadRows.Close()
	}

	status, _ := services.NewProgressCalculator(db, *course).ParticipantStatus(userID, pace)
	switch status {
	case services.ParticipantYellow:
		p.Status = "Behind"
		p.StatusClass = "status-yellow"
	case services.ParticipantRed:
		p.Status = "At risk"
		p.StatusClass = "status-red"
	default:
		p.Status = "On track"
		p.StatusClass = "status-green"
	}

	return p
}

// StudentRunEntry is one course run the student is enrolled in, shown on the
// detail page.
type StudentRunEntry struct {
	Title       string
	StartDate   string
	EndDate     string
	StatusLabel string
	Sequence    int
}

// StudentUnitEntry is one unit of the course with the student's finish state:
// finished (with its finished date) or in progress.
type StudentUnitEntry struct {
	RunningNumber int
	Title         string
	Finished      bool
	FinishedAt    string
}

// StudentSittingEntry is one test registration: with its recorded result
// (attendance, score, pass/fail and note, as recorded) when a result exists,
// or awaiting a result when it does not.
type StudentSittingEntry struct {
	TestNumber int
	TestTitle  string
	Date       string
	HasResult  bool
	Attended   string // "yes" or "no", as recorded
	Score      string // "75 %" or "—" when no percentage was recorded
	Result     string // "passed", "failed", or "—" when not recorded
	Note       string
}

// StudentDetailData is everything the read-only student detail page shows.
type StudentDetailData struct {
	UserID          int64
	Username        string
	Email           string
	Pace            string
	Stats           RunParticipantRow
	HasNextTest     bool
	NextTestNumber  int
	NextTestTitle   string
	Runs            []StudentRunEntry
	FinishedUnits   []StudentUnitEntry
	InProgressUnits []StudentUnitEntry
	Sittings        []StudentSittingEntry
}

// loadStudentRuns lists the non-demo runs of the course the student is
// enrolled in, with their dates, status and the student's sequence in them.
func loadStudentRuns(db *sql.DB, courseID, userID int64) []StudentRunEntry {
	runs := []StudentRunEntry{}
	rows, err := db.Query(`
		SELECT cr.title, cr.start_date, cr.end_date, COALESCE(cr.status, 'active'), cre.sequence
		FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		WHERE cre.user_id = ? AND cr.course_id = ?
		  AND COALESCE(cr.status, 'active') <> 'demo'
		ORDER BY cre.sequence ASC, cr.id ASC`, userID, courseID)
	if err != nil {
		return runs
	}
	defer rows.Close()

	for rows.Next() {
		var run StudentRunEntry
		var status string
		if err := rows.Scan(&run.Title, &run.StartDate, &run.EndDate, &status, &run.Sequence); err != nil {
			continue
		}
		if status == "completed" {
			run.StatusLabel = "Completed"
		} else {
			run.StatusLabel = "Active"
		}
		runs = append(runs, run)
	}
	return runs
}

// loadStudentUnits splits the student's unit progress of the course into
// finished units (with their finished date) and in-progress ones (started but
// not finished).
func loadStudentUnits(db *sql.DB, courseID, userID int64) (finished, inProgress []StudentUnitEntry) {
	finished = []StudentUnitEntry{}
	inProgress = []StudentUnitEntry{}

	rows, err := db.Query(`
		SELECT u.running_number, u.title, up.finished_at
		FROM unit_progress up
		JOIN units u ON u.id = up.unit_id
		WHERE up.user_id = ? AND u.course_id = ?
		  AND up.finished_at IS NOT NULL
		ORDER BY u.running_number ASC`, userID, courseID)
	if err != nil {
		return finished, inProgress
	}
	for rows.Next() {
		var e StudentUnitEntry
		var finishedAt any
		if err := rows.Scan(&e.RunningNumber, &e.Title, &finishedAt); err != nil {
			continue
		}
		e.Finished = true
		e.FinishedAt = humanDate(finishedAt)
		finished = append(finished, e)
	}
	rows.Close()

	rows, err = db.Query(`
		SELECT u.running_number, u.title
		FROM unit_progress up
		JOIN units u ON u.id = up.unit_id
		WHERE up.user_id = ? AND u.course_id = ?
		  AND up.started_at IS NOT NULL AND up.finished_at IS NULL
		ORDER BY u.running_number ASC`, userID, courseID)
	if err != nil {
		return finished, inProgress
	}
	defer rows.Close()

	for rows.Next() {
		var e StudentUnitEntry
		if err := rows.Scan(&e.RunningNumber, &e.Title); err != nil {
			continue
		}
		inProgress = append(inProgress, e)
	}
	return finished, inProgress
}

// loadStudentSittings lists every non-demo test registration of the student in
// the course, in test order, with the recorded result of each (or none).
func loadStudentSittings(db *sql.DB, courseID, userID int64) []StudentSittingEntry {
	sittings := []StudentSittingEntry{}
	rows, err := db.Query(`
		SELECT t.running_number, t.title, td.scheduled_at,
		       res.attended, res.percentage, res.passed, res.notes
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		JOIN test_dates td ON td.id = tr.test_date_id
		LEFT JOIN course_runs cr ON cr.id = td.course_run_id
		LEFT JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND t.course_id = ?
		  AND COALESCE(cr.status, 'active') <> 'demo'
		ORDER BY t.running_number ASC, td.scheduled_at ASC, tr.id ASC`,
		userID, courseID)
	if err != nil {
		return sittings
	}
	defer rows.Close()

	for rows.Next() {
		var s StudentSittingEntry
		var scheduled any
		var attended sql.NullInt64
		var percentage sql.NullFloat64
		var passed sql.NullInt64
		var notes sql.NullString
		if err := rows.Scan(&s.TestNumber, &s.TestTitle, &scheduled,
			&attended, &percentage, &passed, &notes); err != nil {
			continue
		}
		s.Date = humanDate(scheduled)

		if !attended.Valid {
			// Registration with no recorded result yet: awaiting a result.
			sittings = append(sittings, s)
			continue
		}

		s.HasResult = true
		if attended.Int64 == 1 {
			s.Attended = "yes"
		} else {
			s.Attended = "no"
		}
		if percentage.Valid {
			s.Score = strconv.FormatFloat(percentage.Float64, 'f', -1, 64) + " %"
		} else {
			s.Score = "—"
		}
		if passed.Valid {
			if passed.Int64 == 1 {
				s.Result = "passed"
			} else {
				s.Result = "failed"
			}
		} else {
			s.Result = "—"
		}
		s.Note = notes.String
		sittings = append(sittings, s)
	}
	return sittings
}

func humanDate(v any) string {
	if t, ok := parseAnyDate(v); ok {
		return t.Format("02.01.2006")
	}
	if s, ok := v.(string); ok {
		return s
	}
	if b, ok := v.([]byte); ok {
		return string(b)
	}
	return "—"
}

// StudentDetail is the read-only per-student detail page: the student's
// headline statistics (the same figures the run overview shows), the course
// runs they are enrolled in, their finished and in-progress units, and their
// complete test history. It shows; it changes nothing. Only instructors (or
// staff) may open it.
func StudentDetail(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		uid, err := strconv.ParseInt(r.PathValue("uid"), 10, 64)

		course, cu := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}
		if err != nil {
			http.NotFound(w, r)
			return
		}

		var username, email string
		if err := db.QueryRow(`
			SELECT username, email FROM users WHERE id = ?`, uid).Scan(&username, &email); err != nil {
			http.NotFound(w, r)
			return
		}

		pace := "normal"
		var storedPace string
		if err := db.QueryRow(`
			SELECT COALESCE(pace, '') FROM course_users
			WHERE user_id = ? AND course_id = ?`, uid, course.ID).Scan(&storedPace); err == nil && storedPace != "" {
			pace = storedPace
		}

		d := StudentDetailData{
			UserID:   uid,
			Username: username,
			Email:    email,
			Pace:     pace,
		}
		d.Stats = participantStats(db, course, uid, pace)
		if d.Stats.NextTestID != 0 {
			d.HasNextTest = true
			db.QueryRow(`SELECT running_number, title FROM tests WHERE id = ?`,
				d.Stats.NextTestID).Scan(&d.NextTestNumber, &d.NextTestTitle)
		}
		d.Runs = loadStudentRuns(db, course.ID, uid)
		d.FinishedUnits, d.InProgressUnits = loadStudentUnits(db, course.ID, uid)
		d.Sittings = loadStudentSittings(db, course.ID, uid)

		tmpl.Render(w, "courses/student_detail.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      ConsumeFlash(w, r),
			ActiveTab:  "instructor",
			Data:       map[string]any{"Student": d},
		})
	}
}
