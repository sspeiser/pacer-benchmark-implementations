package handlers

import (
	"database/sql"
	"fmt"
	"net/http"
	"strconv"
	"strings"
	"time"

	"pacer/models"
)

// StudentDetailRun is one course run the student is enrolled in.
type StudentDetailRun struct {
	Title       string
	StartDate   string
	EndDate     string
	StatusLabel string
	StatusClass string
	Sequence    int
}

// StudentDetailUnit is one unit the student has started: finished (with its
// finish date) or still in progress.
type StudentDetailUnit struct {
	RunningNumber int
	Title         string
	Finished      bool
	FinishedAt    string
}

// StudentDetailSitting is one test registration of the student, together
// with its recorded result when one exists — the raw facts: attended, score
// (percentage), pass/fail, and any note. A registration without a result yet
// is awaiting.
type StudentDetailSitting struct {
	RunningNumber int
	Title         string
	TestDate      string
	HasResult     bool
	Attended      string // "yes" / "no" as recorded / "— " when awaiting
	Score         string // percentage as recorded, "" when absent
	Result        string // "passed" / "not passed" / "awaiting"
	ResultClass   string
	Notes         string
}

// formatDateText formats a calendar day (stored as YYYY-MM-DD) in the
// application's usual format; an unparseable value is returned as-is.
func formatDateText(raw string) string {
	if t, err := time.Parse("2006-01-02", raw); err == nil {
		return t.Format("02.01.2006")
	}
	return raw
}

// loadStudentRuns lists the course runs the student is enrolled in, in the
// same order the run list uses. Demo runs are excluded, consistent with the
// course-runs figure on the run overview.
func loadStudentRuns(db *sql.DB, courseID, userID int64) []StudentDetailRun {
	rows, err := db.Query(`
		SELECT cr.title, cr.start_date, cr.end_date,
		       COALESCE(cr.status, 'active'), cre.sequence
		FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		WHERE cre.user_id = ? AND cr.course_id = ?
		  AND COALESCE(cr.status, 'active') <> 'demo'
		ORDER BY (cr.semester IS NULL) ASC, cr.semester DESC,
		         COALESCE(cr.study_program, '') ASC, COALESCE(cr.course_level, '') ASC,
		         cre.sequence ASC`, userID, courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var runs []StudentDetailRun
	for rows.Next() {
		var run StudentDetailRun
		var startRaw, endRaw, status string
		if err := rows.Scan(&run.Title, &startRaw, &endRaw, &status, &run.Sequence); err != nil {
			continue
		}
		run.StartDate = formatDateText(startRaw)
		run.EndDate = formatDateText(endRaw)
		cr := models.CourseRun{Status: status}
		run.StatusLabel = cr.StatusLabel()
		run.StatusClass = "run-status-" + strings.ToLower(status)
		if run.StatusClass == "run-status-" {
			run.StatusClass = "run-status-active"
		}
		runs = append(runs, run)
	}
	return runs
}

// loadStudentUnits lists the course units the student has a progress row for:
// the finished ones (with their finish date) and the ones still in progress.
func loadStudentUnits(db *sql.DB, courseID, userID int64) []StudentDetailUnit {
	rows, err := db.Query(`
		SELECT u.running_number, u.title, up.finished_at
		FROM unit_progress up
		JOIN units u ON u.id = up.unit_id
		WHERE up.user_id = ? AND u.course_id = ? AND up.started_at IS NOT NULL
		ORDER BY u.running_number ASC`, userID, courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var units []StudentDetailUnit
	for rows.Next() {
		var unit StudentDetailUnit
		var finished sql.NullTime
		if err := rows.Scan(&unit.RunningNumber, &unit.Title, &finished); err != nil {
			continue
		}
		if finished.Valid {
			unit.Finished = true
			unit.FinishedAt = finished.Time.Format("02.01.2006")
		}
		units = append(units, unit)
	}
	return units
}

// loadStudentSittings lists every test registration the student has for a
// test of the course, with its recorded result when one exists. A
// registration without a result reads as awaiting.
func loadStudentSittings(db *sql.DB, courseID, userID int64) []StudentDetailSitting {
	rows, err := db.Query(`
		SELECT t.running_number, t.title, td.scheduled_at,
		       res.id, res.attended, res.percentage, res.passed, res.notes
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		LEFT JOIN test_dates td ON td.id = tr.test_date_id
		LEFT JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND t.course_id = ?
		ORDER BY td.scheduled_at ASC, t.running_number ASC`, userID, courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var sittings []StudentDetailSitting
	for rows.Next() {
		var s StudentDetailSitting
		var scheduled any
		var resID sql.NullInt64
		var attended sql.NullInt64
		var percentage sql.NullFloat64
		var passed sql.NullInt64
		var notes sql.NullString
		if err := rows.Scan(&s.RunningNumber, &s.Title, &scheduled,
			&resID, &attended, &percentage, &passed, &notes); err != nil {
			continue
		}
		if t, ok := parseAnyDate(scheduled); ok {
			s.TestDate = t.Format("02.01.2006")
		}

		if resID.Valid {
			s.HasResult = true
			if attended.Valid {
				if attended.Int64 == 1 {
					s.Attended = "yes"
				} else {
					s.Attended = "no"
				}
			}
			if percentage.Valid {
				s.Score = fmt.Sprintf("%.4g", percentage.Float64)
			}
			if passed.Valid {
				if passed.Int64 == 1 {
					s.Result = "passed"
					s.ResultClass = "status-passed"
				} else {
					s.Result = "not passed"
					s.ResultClass = "status-failed"
				}
			} else {
				// Graded for attendance but no pass/fail recorded.
				s.Result = ""
			}
			s.Notes = notes.String
		} else {
			s.Attended = "—"
			s.Result = "awaiting"
			s.ResultClass = "status-grey"
		}
		sittings = append(sittings, s)
	}
	return sittings
}

// StudentDetail is the read-only detail page for one student of the course:
// the headline figures the run overview shows for them, the course runs they
// are enrolled in, their finished and in-progress units, and their complete
// test history. It changes nothing.
func StudentDetail(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		targetID, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// The student must exist and be a participant of this course.
		var username, email string
		if err := db.QueryRow(`
			SELECT u.username, u.email
			FROM users u
			JOIN course_users cu ON cu.user_id = u.id
			WHERE u.id = ? AND cu.course_id = ? AND cu.is_participant = 1`,
			targetID, course.ID).Scan(&username, &email); err != nil {
			http.NotFound(w, r)
			return
		}

		// Headline figures: exactly the run overview's numbers for this student.
		p := RunParticipantRow{UserID: targetID, Username: username, Email: email, Name: username}
		var paceFromCourse string
		db.QueryRow(`SELECT COALESCE(pace, '') FROM course_users WHERE user_id = ? AND course_id = ?`,
			targetID, course.ID).Scan(&paceFromCourse)
		if paceFromCourse == "" {
			p.Pace = "normal"
		} else {
			p.Pace = paceFromCourse
		}
		loadParticipantFigures(db, course, &p)

		// Next test, as shown in the run overview (running number + title).
		nextTest := ""
		if p.NextTestID != 0 {
			var num int
			var title string
			if err := db.QueryRow(`SELECT running_number, title FROM tests WHERE id = ?`, p.NextTestID).Scan(&num, &title); err == nil {
				nextTest = fmt.Sprintf("%d: %s", num, title)
			}
		}

		tmpl.Render(w, "courses/student_detail.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Student":  p,
				"NextTest": nextTest,
				"Runs":     loadStudentRuns(db, course.ID, targetID),
				"Units":    loadStudentUnits(db, course.ID, targetID),
				"Sittings": loadStudentSittings(db, course.ID, targetID),
			},
		})
	}
}
