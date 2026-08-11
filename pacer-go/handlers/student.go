package handlers

import (
	"database/sql"
	"net/http"
	"strconv"
	"time"

	"pacer/models"
	"pacer/services"
)

// formatRunDate renders a stored YYYY-MM-DD run date in the app's usual format.
func formatRunDate(s string) string {
	t, err := time.Parse("2006-01-02", s)
	if err != nil {
		return s
	}
	return t.Format("02.01.2006")
}

// InstructorStudentDetail shows a read-only page with one student's whole
// history in the course: the run overview's headline figures, the runs they
// are enrolled in, their unit progress and every test sitting.
func InstructorStudentDetail(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		studentID, _ := strconv.ParseInt(r.PathValue("uid"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireRunManager(w, r, db, slug)
		if course == nil {
			return
		}

		var student models.User
		err := db.QueryRow(`
			SELECT id, username, email, first_name, last_name
			FROM users WHERE id = ?`, studentID).Scan(
			&student.ID, &student.Username, &student.Email,
			&student.FirstName, &student.LastName)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		pace := "normal"
		db.QueryRow(`SELECT pace FROM course_users WHERE user_id = ? AND course_id = ?`,
			studentID, course.ID).Scan(&pace)
		paceLabel := map[string]string{
			"sprint": "Sprint", "normal": "Normal", "marathon": "Marathon",
		}[pace]
		if paceLabel == "" {
			paceLabel = pace
		}

		berlin, _ := time.LoadLocation("Europe/Berlin")
		now := time.Now()
		pc := services.NewProgressCalculator(db, *course)
		stats := computeParticipantStats(db, pc, course, studentID, pace, now, berlin)

		nextTest := ""
		if stats.NextTestFound {
			var n int
			var title string
			if err := db.QueryRow(`SELECT running_number, title FROM tests WHERE id = ?`,
				stats.NextTestID).Scan(&n, &title); err == nil {
				nextTest = strconv.Itoa(n) + ". " + title
			}
		}

		// The course runs the student is enrolled in, over their whole history.
		type RunRow struct {
			Title       string
			StartDate   string
			EndDate     string
			Status      string
			StatusLabel string
			Sequence    int
		}
		var runs []RunRow
		runRows, err := db.Query(`
			SELECT cr.title, cr.start_date, cr.end_date, cr.status, e.sequence
			FROM course_run_enrollments e
			JOIN course_runs cr ON cr.id = e.course_run_id
			WHERE e.user_id = ? AND cr.course_id = ?
			ORDER BY e.sequence ASC, cr.start_date ASC`, studentID, course.ID)
		if err == nil {
			for runRows.Next() {
				var rr RunRow
				if err := runRows.Scan(&rr.Title, &rr.StartDate, &rr.EndDate, &rr.Status, &rr.Sequence); err == nil {
					rr.StartDate = formatRunDate(rr.StartDate)
					rr.EndDate = formatRunDate(rr.EndDate)
					rr.StatusLabel = (&models.CourseRun{Status: rr.Status}).StatusLabel()
					runs = append(runs, rr)
				}
			}
			runRows.Close()
		}

		// Units the student has finished or is still working on.
		type UnitRow struct {
			RunningNumber int
			Title         string
			FinishedAt    *time.Time
		}
		var units []UnitRow
		upRows, err := db.Query(`
			SELECT u.running_number, u.title, up.finished_at
			FROM unit_progress up
			JOIN units u ON u.id = up.unit_id
			WHERE up.user_id = ? AND u.course_id = ?
			  AND (up.started_at IS NOT NULL OR up.finished_at IS NOT NULL)
			ORDER BY u.running_number ASC`, studentID, course.ID)
		if err == nil {
			for upRows.Next() {
				var ur UnitRow
				if err := upRows.Scan(&ur.RunningNumber, &ur.Title, &ur.FinishedAt); err == nil {
					units = append(units, ur)
				}
			}
			upRows.Close()
		}

		// Every test sitting: one row per registration, with the recorded
		// result if one exists.
		type SittingRow struct {
			TestNumber  int
			TestTitle   string
			ScheduledAt time.Time
			HasResult   bool
			Attended    bool
			Score       *float64
			Passed      *bool
			Notes       string
		}
		var sittings []SittingRow
		sitRows, err := db.Query(`
			SELECT t.running_number, t.title, td.scheduled_at,
			       res.id IS NOT NULL, COALESCE(res.attended, 0),
			       res.score_percentage, res.passed, COALESCE(res.notes, '')
			FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			JOIN test_dates td ON td.id = tr.test_date_id
			LEFT JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.user_id = ? AND t.course_id = ?
			ORDER BY td.scheduled_at ASC, t.running_number ASC`, studentID, course.ID)
		if err == nil {
			for sitRows.Next() {
				var sr SittingRow
				if err := sitRows.Scan(&sr.TestNumber, &sr.TestTitle, &sr.ScheduledAt,
					&sr.HasResult, &sr.Attended, &sr.Score, &sr.Passed, &sr.Notes); err == nil {
					sittings = append(sittings, sr)
				}
			}
			sitRows.Close()
		}

		tmpl.Render(w, "courses/student_detail.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Student":   &student,
				"Stats":     stats,
				"NextTest":  nextTest,
				"PaceLabel": paceLabel,
				"Runs":      runs,
				"Units":     units,
				"Sittings":  sittings,
			},
		})
	}
}
