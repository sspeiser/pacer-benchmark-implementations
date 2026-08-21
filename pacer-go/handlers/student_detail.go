package handlers

import (
	"database/sql"
	"encoding/json"
	"net/http"
	"strconv"

	"pacer/models"
)

// StudentEnrolledRun is one of a student's course runs, with the student's
// sequence within it.
type StudentEnrolledRun struct {
	Run      models.CourseRun
	Sequence int
}

// StudentUnit is one entry of the student's unit progress: a finished unit
// (with its finish date) or a started-but-not-finished one.
type StudentUnit struct {
	Number     int
	Title      string
	Finished   bool
	FinishDate string
}

// StudentTestSitting is one test registration of the student with its
// recorded result, if one exists.
type StudentTestSitting struct {
	Number    int
	Title     string
	Date      string
	HasResult bool
	Attended  bool
	Score     string // percentage as recorded, rendered for display
	Passed    bool
	PassRecorded bool // a pass/fail verdict was recorded
	Note      string
}

// formatStoredDate renders a stored date/datetime in the application's usual
// display format; unparseable values are shown as stored.
func formatStoredDate(s string) string {
	if t, ok := parseStoredTime(s); ok {
		return t.Format("02.01.2006")
	}
	return s
}

// loadStudentEnrolledRuns returns the course's non-Demo runs the student is
// enrolled in, in sequence order.
func loadStudentEnrolledRuns(db *sql.DB, courseID, userID int64) ([]StudentEnrolledRun, error) {
	rows, err := db.Query(`
		SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date,
		       cr.weeks, cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
		       cr.semester, cr.study_program, cr.course_level, cr.instructor_id, cr.status,
		       cre.sequence
		FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		WHERE cre.user_id = ? AND cr.course_id = ? AND UPPER(cr.status) <> 'DEMO'
		ORDER BY cre.sequence ASC, cr.start_date ASC`, userID, courseID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var runs []StudentEnrolledRun
	for rows.Next() {
		re := StudentEnrolledRun{}
		var excludedJSON string
		if err := rows.Scan(
			&re.Run.ID, &re.Run.CourseID, &re.Run.Title, &re.Run.StartDate, &re.Run.EndDate,
			&re.Run.Weeks, &excludedJSON, &re.Run.TestDateCount, &re.Run.EnrollmentOpen,
			&re.Run.Semester, &re.Run.StudyProgram, &re.Run.CourseLevel,
			&re.Run.InstructorID, &re.Run.Status, &re.Sequence,
		); err != nil {
			return nil, err
		}
		json.Unmarshal([]byte(excludedJSON), &re.Run.ExcludedWeeks)
		runs = append(runs, re)
	}
	return runs, rows.Err()
}

// loadStudentUnits returns the student's finished and started-but-not-finished
// units of the course, in unit order.
func loadStudentUnits(db *sql.DB, courseID, userID int64) ([]StudentUnit, error) {
	rows, err := db.Query(`
		SELECT u.running_number, u.title, up.started_at, up.finished_at
		FROM unit_progress up
		JOIN units u ON u.id = up.unit_id AND u.course_id = ?
		WHERE up.user_id = ? AND (up.started_at IS NOT NULL OR up.finished_at IS NOT NULL)
		ORDER BY u.running_number ASC`, courseID, userID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var units []StudentUnit
	for rows.Next() {
		ue := StudentUnit{}
		var startedAt, finishedAt sql.NullString
		if err := rows.Scan(&ue.Number, &ue.Title, &startedAt, &finishedAt); err != nil {
			return nil, err
		}
		if finishedAt.Valid {
			ue.Finished = true
			ue.FinishDate = formatStoredDate(finishedAt.String)
		}
		units = append(units, ue)
	}
	return units, rows.Err()
}

// loadStudentTestSittings returns every test registration of the student in
// the course with its recorded result, if any, in test-date order.
func loadStudentTestSittings(db *sql.DB, courseID, userID int64) ([]StudentTestSitting, error) {
	rows, err := db.Query(`
		SELECT t.running_number, t.title, td.scheduled_at,
		       res.attended, res.percentage, res.passed, res.notes
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id AND t.course_id = ?
		JOIN test_dates td ON td.id = tr.test_date_id
		LEFT JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ?
		ORDER BY td.scheduled_at ASC, t.running_number ASC, td.id ASC`, courseID, userID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var sittings []StudentTestSitting
	for rows.Next() {
		s := StudentTestSitting{}
		var scheduled sql.NullString
		var attended sql.NullInt64
		var percentage sql.NullFloat64
		var passed sql.NullInt64
		var notes sql.NullString
		if err := rows.Scan(&s.Number, &s.Title, &scheduled, &attended, &percentage, &passed, &notes); err != nil {
			return nil, err
		}
		if scheduled.Valid {
			s.Date = formatStoredDate(scheduled.String)
		}
		if attended.Valid {
			s.HasResult = true
			s.Attended = attended.Int64 != 0
			if percentage.Valid {
				s.Score = strconv.FormatFloat(percentage.Float64, 'f', -1, 64)
			}
			s.Passed = s.Attended && passed.Valid && passed.Int64 != 0
			// A no-show carries no pass/fail verdict: fail only when attended
			// and a failing result was recorded.
			s.PassRecorded = s.Attended && passed.Valid
			s.Note = notes.String
		}
		sittings = append(sittings, s)
	}
	return sittings, rows.Err()
}

// StudentDetail shows the read-only per-student detail page: the student's
// headline statistics, the course runs they are enrolled in, their unit
// progress and their complete test history, all over the student's whole
// history in the course. Instructor-only; the page changes nothing.
func StudentDetail(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		studentID, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// The student must be a participant of this course.
		var courseUser models.CourseUser
		if err := db.QueryRow(`
			SELECT id, user_id, course_id, is_participant, is_instructor, pace, granted_at, updated_at
			FROM course_users
			WHERE course_id = ? AND user_id = ? AND is_participant = 1`,
			course.ID, studentID).Scan(
			&courseUser.ID, &courseUser.UserID, &courseUser.CourseID,
			&courseUser.IsParticipant, &courseUser.IsInstructor,
			&courseUser.Pace, &courseUser.GrantedAt, &courseUser.UpdatedAt,
		); err == sql.ErrNoRows {
			http.NotFound(w, r)
			return
		} else if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		var student models.User
		if err := db.QueryRow(`
			SELECT id, email, username, first_name, last_name
			FROM users WHERE id = ?`, studentID).Scan(
			&student.ID, &student.Email, &student.Username,
			&student.FirstName, &student.LastName,
		); err != nil {
			http.NotFound(w, r)
			return
		}

		var totalUnits, totalTests int
		db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&totalUnits)
		db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id = ?`, course.ID).Scan(&totalTests)

		var p RunParticipantRow
		p.User = student
		p.CourseUser = courseUser
		populateParticipantFigures(db, course, &p, totalUnits, totalTests)

		runs, err := loadStudentEnrolledRuns(db, course.ID, studentID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		units, err := loadStudentUnits(db, course.ID, studentID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		sittings, err := loadStudentTestSittings(db, course.ID, studentID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		tmpl.Render(w, "courses/student_detail.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: withMyRuns(db, user, course, map[string]any{
				"Student":  p,
				"Runs":     runs,
				"Units":    units,
				"Sittings": sittings,
			}),
		})
	}
}
