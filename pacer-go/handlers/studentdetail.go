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
// the student's sequence within it.
type studentRunRow struct {
	Run      models.CourseRun
	Sequence int
}

// studentUnitRow is one unit the student has made progress on.
type studentUnitRow struct {
	Unit       models.Unit
	FinishedAt *time.Time
}

// studentSittingRow is one test registration together with its recorded
// result, if one exists. A registration without a result is a sitting that is
// still awaiting a result.
type studentSittingRow struct {
	Test     models.Test
	TestDate *time.Time
	Result   *models.TestResult
}

// studentDetailView is the data shown on the student detail page: the same
// headline statistics as the run overview, the course runs the student is
// enrolled in, their finished and in-progress units, and their full test
// history. Everything is read from existing data; nothing is stored.
type studentDetailView struct {
	Student           models.User
	Pace              string
	Status            string
	CourseRuns        int
	UnitsDone         int
	TotalUnits        int
	TestsDone         int
	TotalTests        int
	FailedCount       int
	OpenFailures      int
	HasNextTest       bool
	NextTest          *models.Test
	HasAttended       bool
	DaysSinceAttended int
	RegisteredAhead   bool
	Runs              []studentRunRow
	FinishedUnits     []studentUnitRow
	InProgressUnits   []studentUnitRow
	Sittings          []studentSittingRow
}

// StudentDetail shows an instructor one student's whole history in the
// course, read-only: the headline statistics the run overview shows for the
// student, the course runs they have been part of, the units they have
// finished and are still working on, and every test sitting with its recorded
// result.
func StudentDetail(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		studentIDStr := r.PathValue("id")
		studentID, _ := strconv.ParseInt(studentIDStr, 10, 64)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// The student must be enrolled in at least one run of the course and
		// must not be a staff-role user (staff never appear on any roster).
		var enrolled int
		err := db.QueryRow(`
			SELECT COUNT(*) FROM course_run_enrollments cre
			JOIN course_runs cr ON cr.id = cre.course_run_id
			JOIN users u ON u.id = cre.user_id
			WHERE cre.user_id = ? AND cr.course_id = ? AND u.is_staff = 0`,
			studentID, course.ID).Scan(&enrolled)
		if err != nil || enrolled == 0 {
			http.NotFound(w, r)
			return
		}

		var student models.User
		var pace string
		err = db.QueryRow(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name,
			       COALESCE(cu2.pace, 'normal')
			FROM users u
			LEFT JOIN course_users cu2 ON cu2.user_id = u.id AND cu2.course_id = ?
			WHERE u.id = ?`, course.ID, studentID).Scan(
			&student.ID, &student.Email, &student.Username,
			&student.FirstName, &student.LastName, &pace)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		pc := services.NewProgressCalculator(db, *course)

		// Headline figures, computed exactly as on the run overview.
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

		view := studentDetailView{
			Student:    student,
			Pace:       pace,
			TotalUnits: len(units),
			TotalTests: len(tests),
		}
		for _, u := range units {
			if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
				view.UnitsDone++
			}
		}
		for _, t := range tests {
			if t.Status == services.StatusPassedOnTime || t.Status == services.StatusPassedLate {
				view.TestsDone++
			}
		}

		metrics, err := pc.ComputeStudentTestMetrics(studentID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		view.FailedCount = metrics.TotalFailedSittings
		view.OpenFailures = metrics.FailedSittingsByTest[metrics.NextTestID]
		view.HasNextTest = metrics.NextTestID != 0
		if view.HasNextTest {
			var next models.Test
			scanErr := db.QueryRow(`
				SELECT id, course_id, running_number, title, description, after_unit_id
				FROM tests WHERE id = ? AND course_id = ?`,
				metrics.NextTestID, course.ID).Scan(
				&next.ID, &next.CourseID, &next.RunningNumber, &next.Title,
				&next.Description, &next.AfterUnitID)
			if scanErr == nil {
				view.NextTest = &next
			}
		}
		if metrics.LastAttended != nil {
			view.HasAttended = true
			view.DaysSinceAttended = int(time.Since(*metrics.LastAttended).Hours() / 24)
		}
		view.RegisteredAhead = metrics.RegisteredAhead
		view.Status, _ = pc.ParticipantStatus(studentID, pace)

		// Course runs: the number of (non-Demo) runs of this course the
		// student is enrolled in, matching the run overview's figure.
		db.QueryRow(`
			SELECT COUNT(*) FROM course_run_enrollments cre
			JOIN course_runs cr ON cr.id = cre.course_run_id
			WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'demo'`,
			studentID, course.ID).Scan(&view.CourseRuns)

		// The course runs the student has been part of, in enrolment order.
		runRows, err := db.Query(`
			SELECT cr.id, cr.course_id, cr.title, cr.semester, cr.study_program, cr.course_level,
			       cr.instructor_id, cr.status, cr.start_date, cr.end_date, cr.weeks,
			       cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
			       cre.sequence
			FROM course_runs cr
			JOIN course_run_enrollments cre ON cre.course_run_id = cr.id
			WHERE cre.user_id = ? AND cr.course_id = ?
			ORDER BY cre.sequence ASC, cr.id ASC`, studentID, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		for runRows.Next() {
			var row studentRunRow
			var excludedJSON string
			var semester, studyProgram, courseLevel sql.NullString
			var instructorID sql.NullInt64
			if err := runRows.Scan(
				&row.Run.ID, &row.Run.CourseID, &row.Run.Title, &semester, &studyProgram, &courseLevel,
				&instructorID, &row.Run.Status, &row.Run.StartDate, &row.Run.EndDate, &row.Run.Weeks,
				&excludedJSON, &row.Run.TestDateCount, &row.Run.EnrollmentOpen,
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
			}
			_ = json.Unmarshal([]byte(excludedJSON), &row.Run.ExcludedWeeks)
			view.Runs = append(view.Runs, row)
		}
		runRows.Close()

		// Unit progress: units the student has started, split into finished
		// (with their finish date) and in progress (started, not finished).
		uRows, err := db.Query(`
			SELECT u.id, u.course_id, u.running_number, u.title, up.finished_at
			FROM unit_progress up
			JOIN units u ON u.id = up.unit_id
			WHERE up.user_id = ? AND u.course_id = ? AND up.started_at IS NOT NULL
			ORDER BY u.running_number ASC`, studentID, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		for uRows.Next() {
			var row studentUnitRow
			var finishedAt sql.NullTime
			if err := uRows.Scan(&row.Unit.ID, &row.Unit.CourseID, &row.Unit.RunningNumber,
				&row.Unit.Title, &finishedAt); err != nil {
				continue
			}
			if finishedAt.Valid {
				t := finishedAt.Time
				row.FinishedAt = &t
				view.FinishedUnits = append(view.FinishedUnits, row)
			} else {
				view.InProgressUnits = append(view.InProgressUnits, row)
			}
		}
		uRows.Close()

		// Test history: one row per registration, with its recorded result
		// when one exists, ordered chronologically by test date.
		sRows, err := db.Query(`
			SELECT tr.id, t.id, t.course_id, t.running_number, t.title, t.description, t.after_unit_id,
			       td.scheduled_at,
			       res.id, res.attended, res.score, res.passed, res.notes
			FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			LEFT JOIN test_dates td ON td.id = tr.test_date_id
			LEFT JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.user_id = ? AND t.course_id = ?
			ORDER BY td.scheduled_at ASC, tr.registered_at ASC`, studentID, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		for sRows.Next() {
			var row studentSittingRow
			var regID int64
			var scheduledAt sql.NullTime
			var resID, resAttended, resPassed sql.NullInt64
			var resScore sql.NullFloat64
			var resNotes sql.NullString
			if err := sRows.Scan(
				&regID, &row.Test.ID, &row.Test.CourseID, &row.Test.RunningNumber, &row.Test.Title,
				&row.Test.Description, &row.Test.AfterUnitID,
				&scheduledAt, &resID, &resAttended, &resScore, &resPassed, &resNotes,
			); err != nil {
				continue
			}
			if scheduledAt.Valid {
				t := scheduledAt.Time
				row.TestDate = &t
			}
			if resID.Valid {
				res := &models.TestResult{
					ID:                 resID.Int64,
					TestRegistrationID: regID,
					Attended:           resAttended.Int64 == 1,
					Notes:              resNotes.String,
				}
				if resScore.Valid {
					s := resScore.Float64
					res.Score = &s
				}
				if resPassed.Valid {
					p := resPassed.Int64 == 1
					res.Passed = &p
				}
				row.Result = res
			}
			view.Sittings = append(view.Sittings, row)
		}
		sRows.Close()

		tmpl.Render(w, "courses/student_detail.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Student": view,
			},
		})
	}
}
