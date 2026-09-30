package handlers

import (
	"database/sql"
	"net/http"
	"strconv"
	"strings"
	"time"
)

// CourseStudentRun is one course run the student is enrolled in, as shown on
// the student detail page.
type CourseStudentRun struct {
	Title    string
	Start    *time.Time
	End      *time.Time
	Status   string // "active", "completed" or "demo"
	Sequence int
}

// CourseStudentUnit is one finished or in-progress unit of the student.
type CourseStudentUnit struct {
	RunningNumber int
	Title         string
	Finished      bool
	FinishedAt    *time.Time
}

// CourseStudentSitting is one test registration of the student, together with
// its recorded result when one exists.
type CourseStudentSitting struct {
	RunningNumber int
	Title         string
	TestDate      *time.Time

	HasResult  bool
	Attended   bool
	HasScore   bool
	HasVerdict bool // whether a pass/fail verdict was recorded at all
	Percentage float64
	Passed     *bool

	Notes string
}

// CourseStudentDetail is a read-only detail page for one course participant:
// the same headline figures as the run overview, the course runs the student
// is enrolled in, the units they have finished or are working on, and their
// complete test history. It presents information only.
func CourseStudentDetail(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		uidStr := r.PathValue("uid")
		uid, err := strconv.ParseInt(uidStr, 10, 64)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		user := MustGetUser(r)
		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		var username, email string
		var firstName, lastName sql.NullString
		err = db.QueryRow(`
			SELECT username, email, first_name, last_name
			FROM users WHERE id = ?`, uid).
			Scan(&username, &email, &firstName, &lastName)
		if err == sql.ErrNoRows {
			http.NotFound(w, r)
			return
		}
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		var pace string
		db.QueryRow(`
			SELECT COALESCE(pace, '') FROM course_users
			WHERE user_id = ? AND course_id = ? AND is_participant = 1`,
			uid, course.ID).Scan(&pace)

		name := strings.TrimSpace(firstName.String + " " + lastName.String)
		if name == "" {
			name = username
		}

		p := RunParticipantRow{UserID: uid, Username: username, Email: email, Name: name}
		if pace == "" {
			p.Pace = "normal"
		} else {
			p.Pace = pace
		}
		p = *loadParticipantFigures(db, course, &p)

		// Next test: the figures already give the ID; show number + title.
		nextTest := struct {
			Valid         bool
			RunningNumber int
			Title         string
		}{}
		if p.NextTestID != 0 {
			db.QueryRow(`SELECT running_number, title FROM tests WHERE id = ?`, p.NextTestID).
				Scan(&nextTest.RunningNumber, &nextTest.Title)
			nextTest.Valid = true
		}

		// Course runs the student is enrolled in (demo runs never contribute
		// to a student's figures, so they are not listed here either).
		var runs []CourseStudentRun
		runRows, err := db.Query(`
			SELECT cr.title, cr.start_date, cr.end_date, COALESCE(cr.status, 'active'), cre.sequence
			FROM course_run_enrollments cre
			JOIN course_runs cr ON cr.id = cre.course_run_id
			WHERE cre.user_id = ? AND cr.course_id = ?
			  AND COALESCE(cr.status, 'active') <> 'demo'
			ORDER BY cre.sequence ASC`, uid, course.ID)
		if err == nil {
			for runRows.Next() {
				var run CourseStudentRun
				var start, end string
				if runRows.Scan(&run.Title, &start, &end, &run.Status, &run.Sequence) == nil {
					if t, ok := parseAnyDate(start); ok {
						run.Start = &t
					}
					if t, ok := parseAnyDate(end); ok {
						run.End = &t
					}
				}
				runs = append(runs, run)
			}
			runRows.Close()
		}

		// Units the student has finished or started but not finished.
		units := []CourseStudentUnit{}
		unitRows, err := db.Query(`
			SELECT u.running_number, u.title, up.started_at, up.finished_at
			FROM units u
			LEFT JOIN unit_progress up ON up.unit_id = u.id AND up.user_id = ?
			WHERE u.course_id = ?
			ORDER BY u.running_number ASC`, uid, course.ID)
		if err == nil {
			for unitRows.Next() {
				var u CourseStudentUnit
				var started, finished any
				if unitRows.Scan(&u.RunningNumber, &u.Title, &started, &finished) != nil {
					continue
				}
				if t, ok := parseAnyDate(finished); ok {
					u.Finished = true
					u.FinishedAt = &t
				} else if _, ok := parseAnyDate(started); !ok {
					continue // not started
				}
				// else: started but not finished
				units = append(units, u)
			}
			unitRows.Close()
		}

		// Complete test history: one entry per registration, with its result
		// when recorded.
		sittings := []CourseStudentSitting{}
		sitRows, err := db.Query(`
			SELECT t.running_number, t.title, td.scheduled_at,
			       res.attended, res.percentage, res.passed, res.notes
			FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			LEFT JOIN test_dates td ON td.id = tr.test_date_id
			LEFT JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.user_id = ? AND t.course_id = ?
			ORDER BY t.running_number ASC, td.scheduled_at ASC, tr.registered_at ASC`, uid, course.ID)
		if err == nil {
			for sitRows.Next() {
				var s CourseStudentSitting
				var scheduled any
				var attended sql.NullInt64
				var percentage sql.NullFloat64
				var passed sql.NullInt64
				var notes sql.NullString
				if sitRows.Scan(&s.RunningNumber, &s.Title, &scheduled,
					&attended, &percentage, &passed, &notes) != nil {
					continue
				}
				if t, ok := parseAnyDate(scheduled); ok {
					s.TestDate = &t
				}
				if attended.Valid {
					s.HasResult = true
					s.Attended = attended.Int64 == 1
					if percentage.Valid {
						s.HasScore = true
						s.Percentage = percentage.Float64
					}
					if passed.Valid {
						p := passed.Int64 == 1
						s.Passed = &p
						s.HasVerdict = true
					}
					s.Notes = notes.String
				}
				sittings = append(sittings, s)
			}
			sitRows.Close()
		}

		tmpl.Render(w, "courses/student_detail.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      ConsumeFlash(w, r),
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Student":  p,
				"NextTest": nextTest,
				"Runs":     runs,
				"Units":    units,
				"Sittings": sittings,
			},
		})
	}
}
