package handlers

import (
	"database/sql"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"net/http"
	"strconv"

	"pacer/models"
	"pacer/services"
)

// RunNav holds minimal course run info for sidebar navigation.
type RunNav struct {
	ID    int64
	Title string
}

// EnrichedRenderer wraps DefaultRenderer and enriches PageData.Data with
// "ActiveRuns" (a []RunNav of active runs the current user instructs) when
// rendering an instructor page that has a Course set.
type EnrichedRenderer struct {
	db   *sql.DB
	tmpl *DefaultRenderer
}

// NewEnrichedRenderer creates an enriched renderer.
func NewEnrichedRenderer(db *sql.DB, tmpl *DefaultRenderer) *EnrichedRenderer {
	return &EnrichedRenderer{db: db, tmpl: tmpl}
}

func (e *EnrichedRenderer) Render(w http.ResponseWriter, name string, data PageData) {
	if data.Course != nil && data.ActiveTab == "instructor" && data.User != nil {
		runs := e.loadActiveRunsForUser(data.User.ID, data.Course.ID)
		if _, exists := data.Data["ActiveRuns"]; !exists {
			data.Data["ActiveRuns"] = runs
		}
	}
	e.tmpl.Render(w, name, data)
}

func (e *EnrichedRenderer) loadActiveRunsForUser(userID, courseID int64) []RunNav {
	rows, err := e.db.Query(`
		SELECT cr.id, cr.title FROM course_runs cr
		WHERE cr.course_id = ? AND cr.status = 'active' AND cr.instructor_id = ?
		ORDER BY cr.start_date ASC`, courseID, userID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var runs []RunNav
	for rows.Next() {
		var rn RunNav
		if err := rows.Scan(&rn.ID, &rn.Title); err != nil {
			continue
		}
		runs = append(runs, rn)
	}
	return runs
}

// ParticipantRow holds the data for one participant in a run's overview table.
type ParticipantRow struct {
	User          models.User
	Username      string
	UnitsDone     int
	TotalUnits    int
	TestsPassed   int
	TestsFailed   int
	NextUnit      string
	NextTest      string
	Status        string // GREEN, YELLOW, or RED
	Pace          string
	CourseUserID  int64
}

// RunOverview shows a run-scoped participant overview.
func RunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		if err != nil || runID <= 0 {
			http.NotFound(w, r)
			return
		}
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, instructorName, err := loadCourseRunWithInstructor(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Load enrolled participants
		rows, err := db.Query(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name,
			       cu2.id, cu2.pace, cre.enrolled_at
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			JOIN course_users cu2 ON cu2.user_id = u.id AND cu2.course_id = ?
			WHERE cre.course_run_id = ?
			ORDER BY u.last_name, u.first_name`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var totalUnits int
		db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&totalUnits)

		pc := services.NewProgressCalculator(db, *course)
		totalTests := 0
		db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id = ?`, course.ID).Scan(&totalTests)

		var participants []ParticipantRow
		for rows.Next() {
			var p ParticipantRow
			var enrolledAt string
			if err := rows.Scan(
				&p.User.ID, &p.User.Email, &p.Username, &p.User.FirstName, &p.User.LastName,
				&p.CourseUserID, &p.Pace, &enrolledAt,
			); err != nil {
				continue
			}
			p.TotalUnits = totalUnits

			// Count completed units
			db.QueryRow(`
				SELECT COUNT(*) FROM unit_progress up
				JOIN units u ON u.id = up.unit_id
				WHERE up.user_id = ? AND u.course_id = ? AND up.finished_at IS NOT NULL`,
				p.User.ID, course.ID).Scan(&p.UnitsDone)

			// Count passed tests
			db.QueryRow(`
				SELECT COUNT(*) FROM test_results tr
				JOIN test_registrations tre ON tre.id = tr.test_registration_id
				JOIN tests t ON t.id = tre.test_id
				WHERE tre.user_id = ? AND t.course_id = ? AND tr.passed = 1`,
				p.User.ID, course.ID).Scan(&p.TestsPassed)

			// Count failed tests
			db.QueryRow(`
				SELECT COUNT(*) FROM test_results tr
				JOIN test_registrations tre ON tre.id = tr.test_registration_id
				JOIN tests t ON t.id = tre.test_id
				WHERE tre.user_id = ? AND t.course_id = ? AND tr.passed = 0`,
				p.User.ID, course.ID).Scan(&p.TestsFailed)

			// Next unit (first unfinished by running_number)
			var nextUnitNum int
			err := db.QueryRow(`
				SELECT u.running_number FROM units u
				WHERE u.course_id = ?
				  AND u.id NOT IN (
				    SELECT up.unit_id FROM unit_progress up
				    WHERE up.user_id = ? AND up.finished_at IS NOT NULL
				  )
				ORDER BY u.running_number ASC LIMIT 1`,
				course.ID, p.User.ID).Scan(&nextUnitNum)
			if err == nil {
				p.NextUnit = fmt.Sprintf("Unit %d", nextUnitNum)
			}

			// Next test (first un-registered or no passing result by running_number)
			var nextTestNum int
			err = db.QueryRow(`
				SELECT t.running_number FROM tests t
				WHERE t.course_id = ?
				  AND (t.id NOT IN (
				    SELECT tre.test_id FROM test_registrations tre WHERE tre.user_id = ?
				  ) OR t.id IN (
				    SELECT tre.test_id FROM test_registrations tre
				    JOIN test_results tr ON tr.test_registration_id = tre.id
				    WHERE tre.user_id = ? AND (tr.passed IS NULL OR tr.passed = 0)
				  ))
				ORDER BY t.running_number ASC LIMIT 1`,
				course.ID, p.User.ID, p.User.ID).Scan(&nextTestNum)
			if err == nil {
				p.NextTest = fmt.Sprintf("Test %d", nextTestNum)
			}

			status, _ := pc.ParticipantStatus(p.User.ID, p.Pace)
			p.Status = status

			participants = append(participants, p)
		}

		// CSV export
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="run_%d_participants.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Name", "Email", "Username", "Units Done", "Total Units",
				"Tests Passed", "Tests Failed", "Next Unit", "Next Test", "Status"})
			for _, p := range participants {
				name := p.User.FirstName + " " + p.User.LastName
				if name == "  " || name == "" {
					name = p.Username
				}
				cw.Write([]string{
					name, p.User.Email, p.Username,
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.TestsPassed), strconv.Itoa(p.TestsFailed),
					p.NextUnit, p.NextTest, p.Status,
				})
			}
			cw.Flush()
			return
		}

		tmpl.Render(w, "courses/run_overview.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":            run,
				"InstructorName": instructorName,
				"Participants":   participants,
				"TotalTests":     totalTests,
			},
		})
	}
}

// RunEnrollmentsGET handles GET for the course-run enrollments page.
func RunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if r.Method == http.MethodPost {
			RunEnrollmentsPost(db)(w, r)
			return
		}

		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		if err != nil || runID <= 0 {
			http.NotFound(w, r)
			return
		}
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, _, err := loadCourseRunWithInstructor(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Load enrolled participants
		type EnrolledItem struct {
			User       models.User
			CourseUser int64
			EnrolledAt string
		}
		rows, err := db.Query(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name,
			       cu2.id, cre.enrolled_at
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			JOIN course_users cu2 ON cu2.user_id = u.id AND cu2.course_id = ?
			WHERE cre.course_run_id = ?
			ORDER BY u.last_name, u.first_name`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		var enrolled []EnrolledItem
		for rows != nil && rows.Next() {
			var item EnrolledItem
			if err := rows.Scan(
				&item.User.ID, &item.User.Email, &item.User.Username,
				&item.User.FirstName, &item.User.LastName,
				&item.CourseUser, &item.EnrolledAt,
			); err != nil {
				continue
			}
			enrolled = append(enrolled, item)
		}
		if rows != nil {
			rows.Close()
		}

		// Load participants not enrolled in this run
		type UnenrolledItem struct {
			CourseUserID int64
			User         models.User
		}
		uRows, err := db.Query(`
			SELECT cu2.id, u.id, u.email, u.username, u.first_name, u.last_name
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.course_id = ? AND cu2.is_participant = 1
			  AND cu2.user_id NOT IN (
			    SELECT cre.user_id FROM course_run_enrollments cre WHERE cre.course_run_id = ?
			  )
			ORDER BY u.last_name, u.first_name`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer uRows.Close()

		var unenrolled []UnenrolledItem
		for uRows.Next() {
			var item UnenrolledItem
			if err := uRows.Scan(
				&item.CourseUserID, &item.User.ID, &item.User.Email,
				&item.User.Username, &item.User.FirstName, &item.User.LastName,
			); err != nil {
				continue
			}
			unenrolled = append(unenrolled, item)
		}

		tmpl.Render(w, "courses/run_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":                  run,
				"Enrolled":             enrolled,
				"UnenrolledParticipants": unenrolled,
			},
		})
	}
}

func RunEnrollmentsPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		if err != nil || runID <= 0 {
			http.NotFound(w, r)
			return
		}

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, _, err := loadCourseRunWithInstructor(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		courseUserIDStr := r.FormValue("course_user_id")
		if courseUserIDStr == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "Please select a participant to enroll."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusSeeOther)
			return
		}

		courseUserID, err := strconv.ParseInt(courseUserIDStr, 10, 64)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid participant selection."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusSeeOther)
			return
		}

		// Get user_id from course_users
		var userID int64
		err = db.QueryRow(`SELECT user_id FROM course_users WHERE id = ? AND course_id = ?`,
			courseUserID, course.ID).Scan(&userID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusSeeOther)
			return
		}

		// Check if already enrolled in this run
		var existing int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			userID, runID).Scan(&existing)
		if existing > 0 {
			SetFlash(w, FlashMessage{Type: "info", Message: "Participant is already enrolled in this run."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusSeeOther)
			return
		}

		// Count existing enrollments for this user to set sequence
		var seq int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ?`, userID).Scan(&seq)

		_, err = db.Exec(`INSERT INTO course_run_enrollments (user_id, course_run_id, sequence) VALUES (?, ?, ?)`,
			userID, runID, seq+1)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll participant in run."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusSeeOther)
			return
		}

		// Get username for the message
		var username string
		db.QueryRow(`SELECT username FROM users WHERE id = ?`, userID).Scan(&username)
		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, run.Title)})
		http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusSeeOther)
	}
}

// RunRemoveFromRun removes a participant from a course run.
func RunRemoveFromRun(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		if err != nil || runID <= 0 {
			http.NotFound(w, r)
			return
		}

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		_, _, err = loadCourseRunWithInstructor(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		userIDStr := r.FormValue("user_id")
		if userIDStr == "" {
			userIDStr = r.PathValue("user_id")
		}
		userID, err := strconv.ParseInt(userIDStr, 10, 64)
		if err != nil || userID <= 0 {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		// Get username for the message
		var username string
		err = db.QueryRow(`SELECT username FROM users WHERE id = ?`, userID).Scan(&username)
		if err != nil {
			username = fmt.Sprintf("user %d", userID)
		}

		_, err = db.Exec(`DELETE FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			userID, runID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not remove participant from run."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusSeeOther)
			return
		}

		run, _, _ := loadCourseRunWithInstructor(db, runID, course.ID)
		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, run.Title)})
		http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusSeeOther)
	}
}

// RunTestDatesOverview handles the test dates page reachable from a run's overview.
func RunTestDatesOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		if err != nil || runID <= 0 {
			http.NotFound(w, r)
			return
		}

		course, _ := requireInstructorForMethod(w, r, db, slug, true)
		if course == nil {
			return
		}

		handleRunTestDates(db, tmpl, w, r, slug, runID, course)
	}
}

// RunSchedule shows the schedule page reachable from a run's overview.
func RunSchedule(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		if err != nil || runID <= 0 {
			http.NotFound(w, r)
			return
		}
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		var run models.CourseRun
		var excludedJSON string
		err = db.QueryRow(`
			SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open
			FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(
			&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.EndDate,
			&run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
		)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		run.Status = "active" // default for display; not loaded here
		// Load status
		db.QueryRow(`SELECT status FROM course_runs WHERE id = ?`, runID).Scan(&run.Status)

		jsonData := []byte(excludedJSON)
		_ = json.Unmarshal(jsonData, &run.ExcludedWeeks)

		tdRows, _ := db.Query(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, runID)
		var testDates []models.TestDate
		if tdRows != nil {
			for tdRows.Next() {
				var td models.TestDate
				tdRows.Scan(&td.ID, &td.CourseRunID, &td.ScheduledAt, &td.RegistrationDeadline)
				testDates = append(testDates, td)
			}
			tdRows.Close()
		}

		weeks, err := services.BuildCourseRunSchedule(run, testDates)
		if err != nil {
			http.Error(w, "schedule error", http.StatusInternalServerError)
			return
		}

		tmpl.Render(w, "courses/course_run_schedule.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":          run,
				"Weeks":        weeks,
				"FromOverview": true,
			},
		})
	}
}
