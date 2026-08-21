package handlers

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"net/http"
	"strconv"
	"time"

	"pacer/models"
)

// StudentRunRow is one course run the student is enrolled in, with their
// sequence in it.
type StudentRunRow struct {
	Run      models.CourseRun
	Sequence int
}

// StudentUnitRow is one of the student's units they have started: either
// finished (with its finish date) or still in progress.
type StudentUnitRow struct {
	Number     int
	Title      string
	Finished   bool
	FinishedAt time.Time
}

// TestSittingRow is one test registration ("sitting") with its recorded
// result if one exists. The display strings hold the recorded facts.
type TestSittingRow struct {
	TestLabel   string
	DateLabel   string
	Attended    string // "Yes" / "No" when a result is recorded, else ""
	Score       string // the recorded percentage, e.g. "83.3%", or ""
	ResultLabel string // "Passed" / "Failed", "Awaiting result", or ""
	Notes       string
}

// loadStudentRuns returns the course runs the user is enrolled in, in
// enrollment order, with the user's sequence in each.
func loadStudentRuns(db *sql.DB, courseID, userID int64) []StudentRunRow {
	rows, err := db.Query(`
		SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date, cr.weeks, cr.excluded_weeks,
		       cr.test_date_count, cr.enrollment_open, cr.semester, cr.study_program, cr.course_level,
		       cr.instructor_id, cr.status,
		       cre.sequence
		FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		WHERE cr.course_id = ? AND cre.user_id = ?
		ORDER BY cre.id ASC`, courseID, userID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var runs []StudentRunRow
	for rows.Next() {
		var item StudentRunRow
		var excludedJSON string
		if err := rows.Scan(
			&item.Run.ID, &item.Run.CourseID, &item.Run.Title, &item.Run.StartDate, &item.Run.EndDate,
			&item.Run.Weeks, &excludedJSON, &item.Run.TestDateCount, &item.Run.EnrollmentOpen,
			&item.Run.Semester, &item.Run.StudyProgram, &item.Run.CourseLevel,
			&item.Run.InstructorID, &item.Run.Status,
			&item.Sequence,
		); err != nil {
			continue
		}
		json.Unmarshal([]byte(excludedJSON), &item.Run.ExcludedWeeks)
		runs = append(runs, item)
	}
	return runs
}

// loadStudentUnits returns the user's units they have started, ordered by
// running number: finished units first in their recorded order (the query
// lists by unit number), each flagged finished or in progress.
func loadStudentUnits(db *sql.DB, courseID, userID int64) []StudentUnitRow {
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

	var units []StudentUnitRow
	for rows.Next() {
		var item StudentUnitRow
		var finishedAt *time.Time
		if err := rows.Scan(&item.Number, &item.Title, &finishedAt); err != nil {
			continue
		}
		if finishedAt != nil {
			item.Finished = true
			item.FinishedAt = *finishedAt
		}
		units = append(units, item)
	}
	return units
}

// loadStudentSittings returns every test registration of the user across the
// course, with the recorded result attached where one exists. A
// registration without a result is a sitting awaiting a result.
func loadStudentSittings(db *sql.DB, courseID, userID int64) []TestSittingRow {
	rows, err := db.Query(`
		SELECT t.running_number, t.title, td.scheduled_at,
		       res.id IS NOT NULL, res.attended, res.percentage, res.passed, COALESCE(res.notes, '')
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		JOIN test_dates td ON td.id = tr.test_date_id
		LEFT JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND t.course_id = ?
		ORDER BY td.scheduled_at ASC, t.running_number ASC, tr.id ASC`, userID, courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var sittings []TestSittingRow
	for rows.Next() {
		var item TestSittingRow
		var num int
		var title string
		var scheduledAt time.Time
		var hasResult, attended bool
		var attendedNull sql.NullBool
		var percentage sql.NullFloat64
		var passed sql.NullBool
		var notes string
		if err := rows.Scan(&num, &title, &scheduledAt, &hasResult, &attendedNull, &percentage, &passed, &notes); err != nil {
			continue
		}
		attended = attendedNull.Valid && attendedNull.Bool
		item.TestLabel = fmt.Sprintf("Test %d: %s", num, title)
		item.DateLabel = scheduledAt.Format("02.01.2006")
		item.Notes = notes

		if !hasResult {
			// Registration without a recorded result yet.
			item.ResultLabel = "Awaiting result"
			goto append
		}

		if attended {
			item.Attended = "Yes"
		} else {
			item.Attended = "No"
		}
		if percentage.Valid {
			item.Score = strconv.FormatFloat(percentage.Float64, 'f', 1, 64) + "%"
		}
		if attended {
			if !passed.Valid {
				item.ResultLabel = "—" // graded not yet; attendance and score stand alone
			} else if passed.Bool {
				item.ResultLabel = "Passed"
			} else {
				item.ResultLabel = "Failed"
			}
		} else {
			// A no-show is not a pass or a fail; attendance says the fact.
			item.ResultLabel = "—"
		}
	append:
		sittings = append(sittings, item)
	}
	return sittings
}

// paceLabel renders the stored pace as its user-facing form.
func paceLabel(pace string) string {
	switch pace {
	case "sprint":
		return "Sprint"
	case "marathon":
		return "Marathon"
	default:
		return "Normal"
	}
}

// StudentDetail shows a read-only detail page for one course participant:
// the same headline figures as the run overview, their enrolled course runs,
// their finished and in-progress units, and their complete test history.
func StudentDetail(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		userID, _ := strconv.ParseInt(r.PathValue("userID"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		var student models.User
		var pace string
		err := db.QueryRow(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name, cu.pace
			FROM users u
			JOIN course_users cu ON cu.user_id = u.id AND cu.course_id = ? AND cu.is_participant = 1
			WHERE u.id = ?`, course.ID, userID).
			Scan(&student.ID, &student.Email, &student.Username, &student.FirstName, &student.LastName, &pace)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Headline figures, computed exactly as on the run overview.
		var totalUnits, totalTests int
		db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&totalUnits)
		db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id = ?`, course.ID).Scan(&totalTests)

		figures := RunParticipantRow{
			User:       student,
			CourseUser: models.CourseUser{UserID: student.ID, CourseID: course.ID, Pace: pace},
		}
		figures.fillFigures(db, course, totalUnits, totalTests)

		tmpl.Render(w, "courses/student_detail.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: withMyRuns(db, user, course, map[string]any{
				"Student":     student,
				"Pace":        paceLabel(pace),
				"Figures":     figures,
				"StatusLabel": participantStatusLabel(figures.Status),
				"Runs":        loadStudentRuns(db, course.ID, student.ID),
				"Units":       loadStudentUnits(db, course.ID, student.ID),
				"Sittings":    loadStudentSittings(db, course.ID, student.ID),
			}),
		})
	}
}
