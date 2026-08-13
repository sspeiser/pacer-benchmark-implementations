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

// studentDetailRun is one course run the student is (or was) enrolled in,
// with the student's sequence within it.
type studentDetailRun struct {
	Run      models.CourseRun
	Sequence int
}

// studentDetailUnit is one unit in the student's progress table. FinishedAt
// is non-nil exactly for finished units; a unit that has been started but
// not finished is in progress.
type studentDetailUnit struct {
	Unit       models.Unit
	FinishedAt *time.Time
}

// studentDetailSitting is one test sitting: a registration together with its
// recorded result, if one exists. Result is nil while the sitting is still
// awaiting a result.
type studentDetailSitting struct {
	Test   models.Test
	Date   time.Time
	Result *models.TestResult
}

// studentDetailData carries everything the student detail page shows: the
// headline statistics of the run overview, the course runs, unit progress
// and the complete test history.
type studentDetailData struct {
	Student models.User
	Pace    string

	// Headline statistics, computed exactly as on the run overview.
	CourseRuns      int
	UnitsDone       int
	TotalUnits      int
	TestsDone       int
	TotalTests      int
	FailedCount     int
	OpenFailures    int
	HasNextTest     bool
	DaysSinceAttended int
	HasAttended     bool
	RegisteredAhead bool
	NextTest        *models.Test // the next not-yet-passed test, nil when none
	Status          string       // raw GREEN/YELLOW/RED status

	Runs            []studentDetailRun
	FinishedUnits   []studentDetailUnit
	InProgressUnits []studentDetailUnit
	Sittings        []studentDetailSitting
}

// StudentDetail shows one student across their whole history in the course:
// the headline statistics the run overview shows for them, the course runs
// they are enrolled in, their unit progress and their complete test history.
// It is read-only — it offers no control that changes the student's data —
// and it is reached only by an instructor.
func StudentDetail(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		userIDStr := r.PathValue("userID")
		userID, _ := strconv.ParseInt(userIDStr, 10, 64)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// The student must be a participant of this course. Staff-role users
		// never appear on any overview, so they are not reachable here either.
		var student models.User
		var pace string
		err := db.QueryRow(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name,
			       COALESCE(cu2.pace, 'normal')
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.course_id = ? AND cu2.user_id = ? AND cu2.is_participant = 1 AND u.is_staff = 0`,
			course.ID, userID).Scan(
			&student.ID, &student.Email, &student.Username,
			&student.FirstName, &student.LastName, &pace)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		pc := services.NewProgressCalculator(db, *course)

		// Headline figures, mirroring the run overview exactly.
		units, err := pc.ComputeUnitsWithStatus(student.ID, pace)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		tests, err := pc.ComputeTestsWithStatus(student.ID, pace)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		metrics, err := pc.ComputeStudentTestMetrics(student.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		data := studentDetailData{
			Student:         student,
			Pace:            pace,
			TotalUnits:      len(units),
			TotalTests:      len(tests),
			FailedCount:     metrics.TotalFailedSittings,
			OpenFailures:    metrics.FailedSittingsByTest[metrics.NextTestID],
			HasNextTest:     metrics.NextTestID != 0,
			RegisteredAhead: metrics.RegisteredAhead,
		}
		if metrics.LastAttended != nil {
			data.HasAttended = true
			data.DaysSinceAttended = int(time.Since(*metrics.LastAttended).Hours() / 24)
		}
		for _, u := range units {
			if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
				data.UnitsDone++
			}
		}
		for _, t := range tests {
			if t.Status == services.StatusPassedOnTime || t.Status == services.StatusPassedLate {
				data.TestsDone++
			}
		}
		data.Status, _ = pc.ParticipantStatus(student.ID, pace)

		// Course runs: the number of non-Demo runs of this course the student
		// is enrolled in, and the runs themselves with the student's sequence.
		db.QueryRow(`
			SELECT COUNT(*) FROM course_run_enrollments cre
			JOIN course_runs cr ON cr.id = cre.course_run_id
			WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'demo'`,
			student.ID, course.ID).Scan(&data.CourseRuns)

		runRows, err := db.Query(`
			SELECT cr.id, cr.course_id, cr.title, cr.status, cr.start_date, cr.end_date,
			       cr.weeks, cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
			       cre.sequence
			FROM course_run_enrollments cre
			JOIN course_runs cr ON cr.id = cre.course_run_id
			WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'demo'
			ORDER BY cre.sequence ASC`, student.ID, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		for runRows.Next() {
			var item studentDetailRun
			var excludedJSON string
			if err := runRows.Scan(
				&item.Run.ID, &item.Run.CourseID, &item.Run.Title, &item.Run.Status,
				&item.Run.StartDate, &item.Run.EndDate, &item.Run.Weeks, &excludedJSON,
				&item.Run.TestDateCount, &item.Run.EnrollmentOpen, &item.Sequence,
			); err != nil {
				continue
			}
			_ = json.Unmarshal([]byte(excludedJSON), &item.Run.ExcludedWeeks)
			data.Runs = append(data.Runs, item)
		}
		runRows.Close()

		// Unit progress: finished units (with their finish date) and units
		// started but not finished. Units never touched are not listed.
		for i := range units {
			prog := units[i].Progress
			if prog == nil {
				continue
			}
			if prog.FinishedAt != nil {
				data.FinishedUnits = append(data.FinishedUnits, studentDetailUnit{Unit: units[i].Unit, FinishedAt: prog.FinishedAt})
			} else if prog.StartedAt != nil {
				data.InProgressUnits = append(data.InProgressUnits, studentDetailUnit{Unit: units[i].Unit})
			}
		}

		// Next not-yet-passed test, if any.
		if data.HasNextTest {
			courseTests, err := pc.CourseTests()
			if err == nil {
				for i := range courseTests {
					if courseTests[i].ID == metrics.NextTestID {
						data.NextTest = &courseTests[i]
						break
					}
				}
			}
		}

		// Complete test history: one sitting per registration, with the
		// recorded result when one exists. A registration with no result row
		// is a sitting awaiting a result.
		sitRows, err := db.Query(`
			SELECT tr.test_id, td.scheduled_at,
			       t.running_number, t.title, t.description, t.after_unit_id,
			       res.id, res.attended, res.score, res.passed, res.notes
			FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			JOIN test_dates td ON td.id = tr.test_date_id
			LEFT JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.user_id = ? AND t.course_id = ?
			ORDER BY t.running_number ASC, td.scheduled_at ASC`, student.ID, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		for sitRows.Next() {
			var s studentDetailSitting
			var resID, resAttended, resPassed sql.NullInt64
			var resScore sql.NullFloat64
			var resNotes sql.NullString
			if err := sitRows.Scan(
				&s.Test.ID, &s.Date,
				&s.Test.RunningNumber, &s.Test.Title, &s.Test.Description, &s.Test.AfterUnitID,
				&resID, &resAttended, &resScore, &resPassed, &resNotes,
			); err != nil {
				continue
			}
			if resID.Valid {
				res := &models.TestResult{
					ID:       resID.Int64,
					Attended: resAttended.Int64 == 1,
					Notes:    resNotes.String,
				}
				if resScore.Valid {
					sc := resScore.Float64
					res.Score = &sc
				}
				if resPassed.Valid {
					p := resPassed.Int64 == 1
					res.Passed = &p
				}
				s.Result = res
			}
			data.Sittings = append(data.Sittings, s)
		}
		sitRows.Close()

		tmpl.Render(w, "courses/student_detail.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Student": data,
			},
		})
	}
}
