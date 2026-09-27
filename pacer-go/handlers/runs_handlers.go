package handlers

import (
	"database/sql"
	"encoding/csv"
	"fmt"
	"net/http"
	"strconv"
	"time"

	"pacer/models"
)

// InstructorRuns lists the instructor's active course runs.
func InstructorRuns(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		type RunItem struct {
			ID               int64
			Title            string
			Semester         string
			StudyProgram     string
			CourseLevel      string
			StartDate        string
			EndDate          string
			Weeks            int
			EnrollmentOpen   bool
			Status           string
			EnrollmentsCount int
			TestDatesCount   int
		}
		var runItems []RunItem
		rows, err := db.Query(`
			SELECT cr.id, cr.title, cr.semester, cr.study_program, cr.course_level,
			       cr.start_date, cr.end_date, cr.weeks, cr.enrollment_open, cr.status,
			       (SELECT COUNT(*) FROM course_run_enrollments cre WHERE cre.course_run_id = cr.id),
			       (SELECT COUNT(*) FROM test_dates td WHERE td.course_run_id = cr.id)
			FROM course_runs cr
			WHERE cr.instructor_id = ? AND cr.status = 'active'
			ORDER BY cr.start_date DESC`, user.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()
		for rows.Next() {
			var ri RunItem

			err := rows.Scan(&ri.ID, &ri.Title, &ri.Semester, &ri.StudyProgram, &ri.CourseLevel,
				&ri.StartDate, &ri.EndDate, &ri.Weeks, &ri.EnrollmentOpen, &ri.Status,
				&ri.EnrollmentsCount, &ri.TestDatesCount)

			if err == nil {
				runItems = append(runItems, ri)
			}
		}
		if err != nil && err != sql.ErrNoRows {
			// Non-critical; continue with whatever we collected
		}

		tmpl.Render(w, "courses/instructor_runs.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Runs": runItems,
			},
		})
	}
}

// InstructorRunOverview shows participants list and progress summary for a specific course run.
func InstructorRunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Load run and verify it belongs to the instructor
		var run models.CourseRun
		err = db.QueryRow(`
			SELECT cr.id, cr.title, cr.semester, cr.start_date, cr.end_date,
			       (SELECT COUNT(*) FROM course_run_enrollments cre WHERE cre.course_run_id = cr.id)
			FROM course_runs cr
			WHERE cr.id = ? AND cr.course_id = ? AND cr.instructor_id = ?`,
			runID, course.ID, user.ID).Scan(&run.ID, &run.Title, &run.Semester,
			&run.StartDate, &run.EndDate, &run.EnrollmentOpen)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Load participants for this course
		rows, err := db.Query(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name,
			       cu.pace, cu.granted_at,
			       (SELECT COUNT(*) FROM unit_progress up JOIN units u2 ON u2.id = up.unit_id
			        WHERE up.user_id = u.id AND u2.course_id = ? AND up.finished_at IS NOT NULL),
			       (SELECT COUNT(*) FROM units WHERE course_id = ?)
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.is_participant = 1
			ORDER BY u.last_name, u.first_name`, course.ID, course.ID, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type ParticipantItem struct {
			ID         int64
			Username   string
			Email      string
			FirstName  string
			LastName   string
			Pace       string
			GrantedAt  time.Time
			UnitsDone  int
			TotalUnits int
			Status     string
		}
		var participants []ParticipantItem
		for rows.Next() {
			var p ParticipantItem
			if err := rows.Scan(&p.ID, &p.Email, &p.Username, &p.FirstName, &p.LastName,
				&p.Pace, &p.GrantedAt, &p.UnitsDone, &p.TotalUnits); err == nil {
				if p.UnitsDone >= p.TotalUnits && p.TotalUnits > 0 {
					p.Status = "COMPLETED"
				} else if p.UnitsDone > 0 {
					p.Status = "IN_PROGRESS"
				} else {
					p.Status = "NOT_STARTED"
				}
				participants = append(participants, p)
			}
		}

		// Handle CSV export
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="run_%d_participants.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Email", "Username", "First Name", "Last Name", "Pace", "Units Done", "Total Units", "Status"})
			for _, p := range participants {
				cw.Write([]string{p.Email, p.Username, p.FirstName, p.LastName,
					p.Pace, strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TotalUnits), p.Status})
			}
			cw.Flush()
			return
		}

		tmpl.Render(w, "courses/instructor_run_overview.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":          run,
				"Participants": participants,
			},
		})
	}
}

// InstructorRunParticipants handles participant management scoped to a course run.
func InstructorRunParticipants(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Load run details
		var run models.CourseRun
		err = db.QueryRow(`
			SELECT cr.id, cr.title, cr.semester, cr.start_date, cr.end_date,
			       (SELECT COUNT(*) FROM course_run_enrollments cre WHERE cre.course_run_id = cr.id)
			FROM course_runs cr
			WHERE cr.id = ? AND cr.course_id = ? AND cr.instructor_id = ?`,
			runID, course.ID, user.ID).Scan(&run.ID, &run.Title, &run.Semester,
			&run.StartDate, &run.EndDate, &run.EnrollmentOpen)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Load all course participants with their enrollment status for this run
		rows, err := db.Query(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name,
			       cu.pace, cu.granted_at, cu.is_instructor,
			       (SELECT COUNT(*) FROM course_run_enrollments cre
			        WHERE cre.course_run_id = ? AND cre.user_id = u.id),
			       (SELECT COUNT(*) FROM unit_progress up JOIN units u2 ON u2.id = up.unit_id
			        WHERE up.user_id = u.id AND u2.course_id = ? AND up.finished_at IS NOT NULL),
			       (SELECT COUNT(*) FROM units WHERE course_id = ?)
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ?
			ORDER BY u.last_name, u.first_name`, runID, course.ID, course.ID, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type ParticipantItem struct {
			ID            int64
			Username      string
			Email         string
			FirstName     string
			LastName      string
			Pace          string
			GrantedAt     time.Time
			IsInstructor  bool
			EnrolledCount int
			UnitsDone     int
			TotalUnits    int
		}
		var participants []ParticipantItem
		for rows.Next() {
			var p ParticipantItem
			if err := rows.Scan(&p.ID, &p.Email, &p.Username, &p.FirstName, &p.LastName,
				&p.Pace, &p.GrantedAt, &p.IsInstructor, &p.EnrolledCount, &p.UnitsDone, &p.TotalUnits); err == nil {
				participants = append(participants, p)
			}
		}

		// Load active runs of this course for pace selection
		var allRuns []models.CourseRun
		allRows, _ := db.Query(`
			SELECT id, title FROM course_runs WHERE course_id = ? AND status = 'active'
			ORDER BY start_date DESC`, course.ID)
		if allRows != nil {
			defer allRows.Close()
			for allRows.Next() {
				var cr models.CourseRun
				if err := allRows.Scan(&cr.ID, &cr.Title); err == nil {
					allRuns = append(allRuns, cr)
				}
			}
		}

		tmpl.Render(w, "courses/instructor_run_participants.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":          run,
				"Participants": participants,
				"Runs":         allRuns,
			},
		})
	}
}

// InstructorRunUnits shows the units/tests scoped to a specific course run.
func InstructorRunUnits(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Verify run belongs to instructor
		var run models.CourseRun
		err = db.QueryRow(`SELECT id, title FROM course_runs WHERE id = ? AND course_id = ? AND instructor_id = ?`,
			runID, course.ID, user.ID).Scan(&run.ID, &run.Title)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Load units with enrollment completion stats for this run's participants
		type UnitItem struct {
			ID            int64
			RunningNumber int
			Title         string
			DueDate       *time.Time
		}
		var units []UnitItem
		rows, err := db.Query(`
			SELECT id, running_number, title, due_date
			FROM units WHERE course_id = ? ORDER BY running_number`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()
		for rows.Next() {
			var u UnitItem
			if err := rows.Scan(&u.ID, &u.RunningNumber, &u.Title, &u.DueDate); err == nil {
				units = append(units, u)
			}
		}

		// Count test dates associated with this run
		var testDatesCount int
		db.QueryRow(`SELECT COUNT(*) FROM test_dates WHERE course_run_id = ?`, runID).Scan(&testDatesCount)

		tmpl.Render(w, "courses/instructor_run_units.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":            run,
				"Units":          units,
				"TestDatesCount": testDatesCount,
			},
		})
	}
}

// InstructorRunEnrollments shows the enrollments page for a specific course run.
func InstructorRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Verify run belongs to instructor
		var run models.CourseRun
		err = db.QueryRow(`SELECT id, title FROM course_runs WHERE id = ? AND course_id = ? AND instructor_id = ?`,
			runID, course.ID, user.ID).Scan(&run.ID, &run.Title)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Load enrollments for this run with user details and results
		type EnrollmentItem struct {
			ID              int64
			UserID          int64
			Username        string
			FirstName       string
			LastName        string
			EnrolledAt      time.Time
			TestDateID      *int64
			ResultsGrade    *float64
			Pass            *bool
			ResultedAt      *time.Time
			CourseRunWeeks  int
		}
		var enrollments []EnrollmentItem
		rows, err := db.Query(`
			SELECT cre.id, cre.user_id, u.username, u.first_name, u.last_name, cre.enrolled_at,
			       cre.test_date_id, cre.results_grade, cre.pass, cre.resulted_at,
			       (SELECT weeks FROM course_runs WHERE id = ?)
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.course_run_id = ?`, runID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()
		for rows.Next() {
			var e EnrollmentItem
			if err := rows.Scan(&e.ID, &e.UserID, &e.Username, &e.FirstName, &e.LastName,
				&e.EnrolledAt, &e.TestDateID, &e.ResultsGrade, &e.Pass, &e.ResultedAt, &e.CourseRunWeeks); err == nil {
				enrollments = append(enrollments, e)
			}
		}

		tmpl.Render(w, "courses/instructor_run_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":         run,
				"Enrollments": enrollments,
			},
		})
	}
}
