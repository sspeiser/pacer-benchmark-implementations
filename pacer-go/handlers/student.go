package handlers

import (
	"database/sql"
	"encoding/json"
	"net/http"
	"strconv"
	"time"

	"pacer/models"
	"pacer/services"
)

// studentRunRow is one course run the student is enrolled in, together with
// the student's sequence in it.
type studentRunRow struct {
	Run      models.CourseRun
	Sequence int
}

// studentUnitRow is one unit the student has worked on: finished (FinishedAt
// set) or started but not finished.
type studentUnitRow struct {
	Number     int
	Title      string
	FinishedAt *time.Time
}

// studentSittingRow is one test registration of the student, with its test,
// its test date and the recorded result if one exists.
type studentSittingRow struct {
	Test     models.Test
	TestDate models.TestDate
	Result   *models.TestResult
}

// StudentDetail shows one student across their whole history in the course:
// the same headline figures the run overview shows, the course runs they are
// enrolled in, their finished and in-progress units, and their complete test
// history. It is strictly read-only — nothing on the page changes the
// student's data. It is reachable only by an instructor of the course.
func StudentDetail(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		studentIDStr := r.PathValue("studentID")
		studentID, _ := strconv.ParseInt(studentIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// The student must be a participant of the course.
		var student models.User
		err := db.QueryRow(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name
			FROM course_users c
			JOIN users u ON u.id = c.user_id
			WHERE c.course_id = ? AND c.user_id = ? AND c.is_participant = 1`,
			course.ID, studentID).Scan(
			&student.ID, &student.Email, &student.Username, &student.FirstName, &student.LastName)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		var pace string
		err = db.QueryRow(`SELECT pace FROM course_users WHERE user_id = ? AND course_id = ?`,
			studentID, course.ID).Scan(&pace)
		if err != nil || pace == "" {
			pace = "normal"
		}

		pc := services.NewProgressCalculator(db, *course)

		// Headline figures — the same numbers the run overview computes, over
		// the student's whole history in the course.
		units, err := pc.ComputeUnitsWithStatus(studentID, pace)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		tests, err := pc.ComputeTestsWithStatus(studentID, pace)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		metrics, err := pc.ComputeStudentTestMetrics(studentID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		status, _ := pc.ParticipantStatus(studentID, pace)

		unitsDone := 0
		for _, u := range units {
			if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
				unitsDone++
			}
		}
		testsDone := 0
		for _, t := range tests {
			if t.Status == services.StatusPassedOnTime || t.Status == services.StatusPassedLate {
				testsDone++
			}
		}

		// Course runs the student is enrolled in — non-Demo only, matching the
		// run overview's course-runs figure — with the student's sequence.
		runs, err := loadStudentRuns(db, course.ID, studentID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		// Unit progress: finished units (with their finish date) and units
		// started but not finished, each identified by unit number and title.
		var unitRows []studentUnitRow
		for _, u := range units {
			if u.Progress == nil {
				continue
			}
			if u.Progress.StartedAt != nil || u.Progress.FinishedAt != nil {
				unitRows = append(unitRows, studentUnitRow{
					Number:     u.Unit.RunningNumber,
					Title:      u.Unit.Title,
					FinishedAt: u.Progress.FinishedAt,
				})
			}
		}

		// Test history: every registration across the whole history, with its
		// test, test date and the recorded result if one exists.
		sittings, err := loadStudentSittings(db, studentID, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		// Next test: the lowest-numbered test with no recorded passing result.
		var nextTest *models.Test
		if metrics.NextTestID != 0 {
			for _, t := range tests {
				if t.Test.ID == metrics.NextTestID {
					tt := t.Test
					nextTest = &tt
					break
				}
			}
		}

		var daysSinceAttended int
		hasAttended := false
		if metrics.LastAttended != nil {
			hasAttended = true
			daysSinceAttended = int(time.Since(*metrics.LastAttended).Hours() / 24)
		}

		tmpl.Render(w, "courses/student_detail.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Student":           student,
				"Pace":              pace,
				"CourseRunsCount":   len(runs),
				"UnitsDone":         unitsDone,
				"TotalUnits":        len(units),
				"TestsDone":         testsDone,
				"TotalTests":        len(tests),
				"FailedCount":       metrics.TotalFailedSittings,
				"OpenFailures":      metrics.FailedSittingsByTest[metrics.NextTestID],
				"HasNextTest":       metrics.NextTestID != 0,
				"NextTest":          nextTest,
				"DaysSinceAttended": daysSinceAttended,
				"HasAttended":       hasAttended,
				"RegisteredAhead":   metrics.RegisteredAhead,
				"Status":            status,
				"Runs":              runs,
				"Units":             unitRows,
				"Sittings":          sittings,
			},
		})
	}
}

// loadStudentRuns loads the course runs a student is enrolled in — non-Demo
// runs only, the same scope the run overview's course-runs figure uses —
// ordered by the student's sequence in each.
func loadStudentRuns(db *sql.DB, courseID, userID int64) ([]studentRunRow, error) {
	rows, err := db.Query(`
		SELECT cr.id, cr.course_id, cr.title, cr.semester, cr.study_program, cr.course_level,
		       cr.instructor_id, u.username, cr.status, cr.start_date, cr.end_date, cr.weeks,
		       cr.excluded_weeks, cr.test_date_count, cr.enrollment_open, cre.sequence
		FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		LEFT JOIN users u ON u.id = cr.instructor_id
		WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'demo'
		ORDER BY cre.sequence ASC, cr.id ASC`, userID, courseID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var result []studentRunRow
	for rows.Next() {
		var row studentRunRow
		var excludedJSON string
		var semester, studyProgram, courseLevel sql.NullString
		var instructorID sql.NullInt64
		var username sql.NullString
		if err := rows.Scan(
			&row.Run.ID, &row.Run.CourseID, &row.Run.Title, &semester, &studyProgram, &courseLevel,
			&instructorID, &username, &row.Run.Status, &row.Run.StartDate, &row.Run.EndDate,
			&row.Run.Weeks, &excludedJSON, &row.Run.TestDateCount, &row.Run.EnrollmentOpen,
			&row.Sequence,
		); err != nil {
			continue
		}
		row.Run.Semester = semester.String
		row.Run.StudyProgram = studyProgram.String
		row.Run.CourseLevel = courseLevel.String
		if instructorID.Valid {
			id := instructorID.Int64
			row.Run.InstructorID = &id
			if username.Valid {
				row.Run.Instructor = &models.User{ID: id, Username: username.String}
			}
		}
		_ = json.Unmarshal([]byte(excludedJSON), &row.Run.ExcludedWeeks)
		result = append(result, row)
	}
	return result, rows.Err()
}

// loadStudentSittings loads every test registration of the student in the
// course — the complete test history — with the test, the test date and the
// recorded result when one exists.
func loadStudentSittings(db *sql.DB, userID, courseID int64) ([]studentSittingRow, error) {
	rows, err := db.Query(`
		SELECT tr.id, tr.test_id,
		       t.running_number, t.title,
		       td.id, td.scheduled_at,
		       res.id, res.attended, res.score, res.passed, res.notes
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		JOIN test_dates td ON td.id = tr.test_date_id
		LEFT JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND t.course_id = ?
		ORDER BY t.running_number ASC, td.scheduled_at ASC, tr.id ASC`, userID, courseID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var sittings []studentSittingRow
	for rows.Next() {
		var s studentSittingRow
		var regID, testID, testDateID int64
		var scheduledAt time.Time
		var resID sql.NullInt64
		var attended sql.NullInt64
		var score sql.NullFloat64
		var passed sql.NullInt64
		var notes sql.NullString
		if err := rows.Scan(
			&regID, &testID,
			&s.Test.RunningNumber, &s.Test.Title,
			&testDateID, &scheduledAt,
			&resID, &attended, &score, &passed, &notes,
		); err != nil {
			continue
		}
		s.Test.ID = testID
		s.TestDate = models.TestDate{ID: testDateID, ScheduledAt: scheduledAt}
		if resID.Valid {
			res := &models.TestResult{
				ID:                 resID.Int64,
				TestRegistrationID: regID,
				Attended:           attended.Int64 == 1,
				Notes:              notes.String,
			}
			if score.Valid {
				v := score.Float64
				res.Score = &v
			}
			if passed.Valid {
				p := passed.Int64 == 1
				res.Passed = &p
			}
			s.Result = res
		}
		sittings = append(sittings, s)
	}
	return sittings, rows.Err()
}
