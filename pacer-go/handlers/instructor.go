package handlers

import (
	"regexp"
	"database/sql"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"strings"
	"net/http"
	"strconv"
	"time"

	"pacer/models"
	"pacer/services"
)

// requireInstructor checks that the current user is an instructor for the course.
// Returns course and courseUser or writes error and returns nil, nil.
func requireInstructor(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil
	}
	if cu == nil || !cu.IsInstructor {
		http.Error(w, "forbidden", http.StatusForbidden)
		return nil, nil
	}
	return course, cu
}

// InstructorDashboard shows the instructor dashboard.
func InstructorDashboard(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Stats
		var participantCount, requestCount, runCount int
		db.QueryRow(`SELECT COUNT(*) FROM course_users WHERE course_id = ? AND is_participant = 1`, course.ID).Scan(&participantCount)
		db.QueryRow(`SELECT COUNT(*) FROM course_access_requests WHERE course_id = ?`, course.ID).Scan(&requestCount)
		db.QueryRow(`SELECT COUNT(*) FROM course_runs WHERE course_id = ?`, course.ID).Scan(&runCount)

		tmpl.Render(w, "courses/instructor_dashboard.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"ParticipantCount": participantCount,
				"RequestCount":     requestCount,
				"RunCount":         runCount,
			},
		})
	}
}

// InstructorOverview shows participant progress table.
func InstructorOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Load participants
		rows, err := db.Query(`
			SELECT u.id, u.email, u.first_name, u.last_name,
			       cu2.pace, cu2.granted_at
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.course_id = ? AND cu2.is_participant = 1
			ORDER BY u.last_name, u.first_name`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type ParticipantRow struct {
			User      models.User
			Pace      string
			GrantedAt time.Time
			Status    string
			UnitsDone int
			TotalUnits int
		}

		// Get total units count
		var totalUnits int
		db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&totalUnits)

		pc := services.NewProgressCalculator(db, *course)
		var participants []ParticipantRow
		for rows.Next() {
			var p ParticipantRow
			if err := rows.Scan(&p.User.ID, &p.User.Email, &p.User.FirstName, &p.User.LastName,
				&p.Pace, &p.GrantedAt); err != nil {
				continue
			}
			p.TotalUnits = totalUnits

			// Count completed units
			db.QueryRow(`
				SELECT COUNT(*) FROM unit_progress up
				JOIN units u ON u.id = up.unit_id
				WHERE up.user_id = ? AND u.course_id = ? AND up.finished_at IS NOT NULL`,
				p.User.ID, course.ID).Scan(&p.UnitsDone)

			// Compute RAG status
			status, _ := pc.ParticipantStatus(p.User.ID, p.Pace)
			p.Status = status

			participants = append(participants, p)
		}

		// CSV export
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="participants_%s.csv"`, slug))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Email", "First Name", "Last Name", "Pace", "Units Done", "Total Units", "Status"})
			for _, p := range participants {
				cw.Write([]string{
					p.User.Email, p.User.FirstName, p.User.LastName,
					p.Pace,
					strconv.Itoa(p.UnitsDone),
					strconv.Itoa(p.TotalUnits),
					p.Status,
				})
			}
			cw.Flush()
			return
		}

		tmpl.Render(w, "courses/participant_overview.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Participants": participants,
			},
		})
	}
}

// ManageAccessRequests shows pending access requests.
func ManageAccessRequests(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		rows, err := db.Query(`
			SELECT car.id, car.user_id, car.requested_at,
			       u.email, u.first_name, u.last_name
			FROM course_access_requests car
			JOIN users u ON u.id = car.user_id
			WHERE car.course_id = ?
			ORDER BY car.requested_at ASC`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type RequestRow struct {
			ID          int64
			User        models.User
			RequestedAt time.Time
		}
		var requests []RequestRow
		for rows.Next() {
			var req RequestRow
			rows.Scan(&req.ID, &req.User.ID, &req.RequestedAt,
				&req.User.Email, &req.User.FirstName, &req.User.LastName)
			requests = append(requests, req)
		}

		tmpl.Render(w, "courses/manage_access_requests.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Requests": requests,
			},
		})
	}
}

// ApproveAccessRequest approves a pending access request with pace.
func ApproveAccessRequest(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		reqIDStr := r.PathValue("id")
		reqID, _ := strconv.ParseInt(reqIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		pace := r.FormValue("pace")
		if pace == "" {
			pace = "normal"
		}

		// Get the request
		var userID int64
		err := db.QueryRow(`SELECT user_id FROM course_access_requests WHERE id = ? AND course_id = ?`,
			reqID, course.ID).Scan(&userID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Request not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/requests", http.StatusFound)
			return
		}

		// Create or update course_users
		_, err = db.Exec(`
			INSERT INTO course_users (user_id, course_id, is_participant, pace)
			VALUES (?, ?, 1, ?)
			ON CONFLICT(user_id, course_id) DO UPDATE SET
				is_participant = 1,
				pace = excluded.pace,
				updated_at = CURRENT_TIMESTAMP`,
			userID, course.ID, pace)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Error granting access."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/requests", http.StatusFound)
			return
		}

		// Delete the request
		db.Exec(`DELETE FROM course_access_requests WHERE id = ?`, reqID)

		SetFlash(w, FlashMessage{Type: "success", Message: "Access request approved."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/requests", http.StatusFound)
	}
}

// RejectAccessRequest deletes a pending access request.
func RejectAccessRequest(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		reqIDStr := r.PathValue("id")
		reqID, _ := strconv.ParseInt(reqIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		db.Exec(`DELETE FROM course_access_requests WHERE id = ? AND course_id = ?`, reqID, course.ID)
		SetFlash(w, FlashMessage{Type: "success", Message: "Access request rejected."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/requests", http.StatusFound)
	}
}

// ManageParticipants shows all course participants.
func ManageParticipants(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		rows, err := db.Query(`
			SELECT u.id, u.email, u.first_name, u.last_name,
			       cu2.id, cu2.is_participant, cu2.is_instructor, cu2.pace, cu2.granted_at
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.course_id = ? AND cu2.is_participant = 1
			ORDER BY u.last_name, u.first_name`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type ParticipantItem struct {
			User       models.User
			CourseUser models.CourseUser
		}
		var participants []ParticipantItem
		for rows.Next() {
			var item ParticipantItem
			rows.Scan(
				&item.User.ID, &item.User.Email, &item.User.FirstName, &item.User.LastName,
				&item.CourseUser.ID, &item.CourseUser.IsParticipant, &item.CourseUser.IsInstructor,
				&item.CourseUser.Pace, &item.CourseUser.GrantedAt,
			)
			participants = append(participants, item)
		}

		tmpl.Render(w, "courses/manage_participants.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Participants": participants,
			},
		})
	}
}

// RemoveParticipant removes the participant role from a user.
func RemoveParticipant(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		userIDStr := r.PathValue("id")
		targetUserID, _ := strconv.ParseInt(userIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Check if user is also instructor
		var cu models.CourseUser
		err := db.QueryRow(`SELECT id, is_instructor FROM course_users WHERE user_id = ? AND course_id = ?`,
			targetUserID, course.ID).Scan(&cu.ID, &cu.IsInstructor)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/participants", http.StatusFound)
			return
		}

		if cu.IsInstructor {
			// Only remove participant flag
			db.Exec(`UPDATE course_users SET is_participant = 0, updated_at = CURRENT_TIMESTAMP WHERE id = ?`, cu.ID)
		} else {
			// Delete entirely
			db.Exec(`DELETE FROM course_users WHERE id = ?`, cu.ID)
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Participant removed."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/participants", http.StatusFound)
	}
}

// ChangeParticipantPace changes the pace for a participant.
func ChangeParticipantPace(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		userIDStr := r.PathValue("id")
		targetUserID, _ := strconv.ParseInt(userIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		pace := r.FormValue("pace")

		db.Exec(`UPDATE course_users SET pace = ?, updated_at = CURRENT_TIMESTAMP WHERE user_id = ? AND course_id = ?`,
			pace, targetUserID, course.ID)

		SetFlash(w, FlashMessage{Type: "success", Message: "Pace updated."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/participants", http.StatusFound)
	}
}

// ManageCourseRuns shows the course runs list.
func ManageCourseRuns(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		rows, err := db.Query(`
			SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks,
			       test_date_count, enrollment_open
			FROM course_runs WHERE course_id = ? ORDER BY start_date ASC`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type TestDateItem struct {
			TestDate          models.TestDate
			RegistrationCount int
		}
		type RunItem struct {
			Run             models.CourseRun
			EnrollmentCount int
			TestDates       []TestDateItem
		}
		var runItems []RunItem
		for rows.Next() {
			var item RunItem
			var excludedJSON string
			if err := rows.Scan(
				&item.Run.ID, &item.Run.CourseID, &item.Run.Title, &item.Run.StartDate, &item.Run.EndDate,
				&item.Run.Weeks, &excludedJSON, &item.Run.TestDateCount, &item.Run.EnrollmentOpen,
			); err != nil {
				continue
			}
			json.Unmarshal([]byte(excludedJSON), &item.Run.ExcludedWeeks)
			db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ?`, item.Run.ID).Scan(&item.EnrollmentCount)

			tdRows, _ := db.Query(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, item.Run.ID)
			if tdRows != nil {
				for tdRows.Next() {
					var td TestDateItem
					tdRows.Scan(&td.TestDate.ID, &td.TestDate.CourseRunID, &td.TestDate.ScheduledAt, &td.TestDate.RegistrationDeadline)
					db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ?`, td.TestDate.ID).Scan(&td.RegistrationCount)
					item.TestDates = append(item.TestDates, td)
				}
				tdRows.Close()
			}

			runItems = append(runItems, item)
		}

		tmpl.Render(w, "courses/manage_course_runs.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"CourseRuns": runItems,
			},
		})
	}
}

// CourseRunSchedule shows the week grid for a course run.
func CourseRunSchedule(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		var run models.CourseRun
		var excludedJSON string
		err := db.QueryRow(`
			SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open
			FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(
			&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.EndDate,
			&run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
		)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)

		// Load test dates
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
				"Run":   run,
				"Weeks": weeks,
			},
		})
	}
}

// CreateTestDatesForm shows the test date creation form.
func CreateTestDatesForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		var run models.CourseRun
		err := db.QueryRow(`SELECT id, course_id, title, start_date, test_date_count FROM course_runs WHERE id = ? AND course_id = ?`,
			runID, course.ID).Scan(&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.TestDateCount)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Existing test dates
		tdRows, _ := db.Query(`SELECT id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at`, runID)
		var existing []models.TestDate
		if tdRows != nil {
			for tdRows.Next() {
				var td models.TestDate
				tdRows.Scan(&td.ID, &td.ScheduledAt, &td.RegistrationDeadline)
				existing = append(existing, td)
			}
			tdRows.Close()
		}

		tmpl.Render(w, "courses/create_test_dates.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":           run,
				"ExistingDates": existing,
			},
		})
	}
}

// CreateTestDatesPost saves new test dates.
func CreateTestDatesPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		var run models.CourseRun
		err := db.QueryRow(`SELECT id, course_id, test_date_count FROM course_runs WHERE id = ? AND course_id = ?`,
			runID, course.ID).Scan(&run.ID, &run.CourseID, &run.TestDateCount)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		firstDateStr := r.FormValue("first_date")
		firstTimeStr := r.FormValue("first_time")
		intervalWeeksStr := r.FormValue("interval")
		numberOfTestsStr := r.FormValue("number_of_tests")
		skipDatesStr := r.FormValue("skip_dates") // comma-separated dates
		removeExisting := r.FormValue("remove_existing") == "1"

		if firstDateStr == "" || firstTimeStr == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "First date and time are required."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/create-test-dates/", http.StatusFound)
			return
		}

		intervalWeeks, _ := strconv.Atoi(intervalWeeksStr)
		if intervalWeeks < 1 {
			intervalWeeks = 1
		}

		if numberOfTests, err := strconv.Atoi(numberOfTestsStr); err == nil && numberOfTests > 0 {
			run.TestDateCount = numberOfTests
		}

		berlin, _ := time.LoadLocation("Europe/Berlin")
		firstDateTime, err := time.ParseInLocation("2006-01-02 15:04", firstDateStr+" "+firstTimeStr, berlin)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid date/time format."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/create-test-dates/", http.StatusFound)
			return
		}

		// Parse skip dates
		skipSet := make(map[string]bool)
		if skipDatesStr != "" {
			for _, d := range splitComma(skipDatesStr) {
				skipSet[d] = true
			}
		}

		if removeExisting {
			// Delete test dates with no registrations
			db.Exec(`
				DELETE FROM test_dates WHERE course_run_id = ? AND id NOT IN (
					SELECT test_date_id FROM test_registrations
				)`, runID)
		}

		// Generate dates
		count := run.TestDateCount
		generated := 0
		current := firstDateTime
		for generated < count {
			dateKey := current.Format("2006-01-02")
			if !skipSet[dateKey] {
				// registration_deadline = midnight (00:00) the day before in Berlin
				deadline := time.Date(current.Year(), current.Month(), current.Day(), 0, 0, 0, 0, berlin)
				deadline = deadline.AddDate(0, 0, -1)

				db.Exec(`INSERT INTO test_dates (course_run_id, scheduled_at, registration_deadline) VALUES (?, ?, ?)`,
					runID, current, deadline)
				generated++
			}
			current = current.AddDate(0, 0, intervalWeeks*7)
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Created %d test dates.", generated)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
	}
}

func splitComma(s string) []string {
	var result []string
	for _, part := range splitBy(s, ',') {
		if trimmed := trimSpace(part); trimmed != "" {
			result = append(result, trimmed)
		}
	}
	return result
}

func splitBy(s string, sep rune) []string {
	var parts []string
	start := 0
	for i, c := range s {
		if c == sep {
			parts = append(parts, s[start:i])
			start = i + 1
		}
	}
	parts = append(parts, s[start:])
	return parts
}

func trimSpace(s string) string {
	start, end := 0, len(s)
	for start < end && (s[start] == ' ' || s[start] == '\t' || s[start] == '\n' || s[start] == '\r') {
		start++
	}
	for end > start && (s[end-1] == ' ' || s[end-1] == '\t' || s[end-1] == '\n' || s[end-1] == '\r') {
		end--
	}
	return s[start:end]
}

// ExportTestDateCSV exports test registrations for a test date as CSV.
func ExportTestDateCSV(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		testDateIDStr := r.PathValue("id")
		testDateID, _ := strconv.ParseInt(testDateIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Verify test date belongs to this course
		var runCourseID int64
		err := db.QueryRow(`
			SELECT cr.course_id FROM test_dates td
			JOIN course_runs cr ON cr.id = td.course_run_id
			WHERE td.id = ?`, testDateID).Scan(&runCourseID)
		if err != nil || runCourseID != course.ID {
			http.NotFound(w, r)
			return
		}

		rows, err := db.Query(`
			SELECT u.email, u.first_name, u.last_name, t.title, t.running_number,
			       tr.registered_at,
			       res.attended, res.percentage, res.passed, res.notes
			FROM test_registrations tr
			JOIN users u ON u.id = tr.user_id
			JOIN tests t ON t.id = tr.test_id
			LEFT JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.test_date_id = ?
			ORDER BY u.last_name, u.first_name`, testDateID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		w.Header().Set("Content-Type", "text/csv")
		w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="test_date_%d.csv"`, testDateID))
		cw := csv.NewWriter(w)
		cw.Write([]string{"Email", "First Name", "Last Name", "Test", "Test #", "Registered At", "Attended", "Percentage", "Passed", "Notes"})

		for rows.Next() {
			var email, firstName, lastName, testTitle string
			var testNum int
			var registeredAt time.Time
			var attended sql.NullInt64
			var percentage sql.NullFloat64
			var passed sql.NullInt64
			var notes sql.NullString
			rows.Scan(&email, &firstName, &lastName, &testTitle, &testNum,
				&registeredAt, &attended, &percentage, &passed, &notes)

			cw.Write([]string{
				email, firstName, lastName, testTitle, strconv.Itoa(testNum),
				registeredAt.Format("2006-01-02 15:04"),
				nullIntToStr(attended), nullFloatToStr(percentage),
				nullIntToBool(passed), notes.String,
			})
		}
		cw.Flush()
	}
}

// RecordTestResultsForm shows the results recording form.
func RecordTestResultsForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		testDateIDStr := r.PathValue("id")
		testDateID, _ := strconv.ParseInt(testDateIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		var td models.TestDate
		err := db.QueryRow(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE id = ?`, testDateID).
			Scan(&td.ID, &td.CourseRunID, &td.ScheduledAt, &td.RegistrationDeadline)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Verify belongs to course
		var runCourseID int64
		db.QueryRow(`SELECT course_id FROM course_runs WHERE id = ?`, td.CourseRunID).Scan(&runCourseID)
		if runCourseID != course.ID {
			http.NotFound(w, r)
			return
		}

		type RegistrationRow struct {
			Reg    models.TestRegistration
			User   models.User
			Test   models.Test
			Result *models.TestResult
		}

		rows, err := db.Query(`
			SELECT tr.id, tr.user_id, tr.test_id, tr.test_date_id,
			       u.email, u.first_name, u.last_name,
			       t.id, t.running_number, t.title,
			       res.id, res.attended, res.percentage, res.passed, res.notes
			FROM test_registrations tr
			JOIN users u ON u.id = tr.user_id
			JOIN tests t ON t.id = tr.test_id
			LEFT JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.test_date_id = ?
			ORDER BY t.running_number, u.last_name, u.first_name`, testDateID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var registrations []RegistrationRow
		for rows.Next() {
			var row RegistrationRow
			var resID, resAttended, resPassed sql.NullInt64
			var resPercentage sql.NullFloat64
			var resNotes sql.NullString
			rows.Scan(
				&row.Reg.ID, &row.Reg.UserID, &row.Reg.TestID, &row.Reg.TestDateID,
				&row.User.Email, &row.User.FirstName, &row.User.LastName,
				&row.Test.ID, &row.Test.RunningNumber, &row.Test.Title,
				&resID, &resAttended, &resPercentage, &resPassed, &resNotes,
			)
			if resID.Valid {
				res := &models.TestResult{
					ID:                 resID.Int64,
					TestRegistrationID: row.Reg.ID,
					Attended:           resAttended.Int64 == 1,
					Notes:              resNotes.String,
				}
				if resPercentage.Valid {
					pct := resPercentage.Float64
					res.Percentage = &pct
				}
				if resPassed.Valid {
					passed := resPassed.Int64 == 1
					res.Passed = &passed
				}
				row.Result = res
			}
			registrations = append(registrations, row)
		}

		tmpl.Render(w, "courses/record_test_results.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"TestDate":      td,
				"Registrations": registrations,
			},
		})
	}
}

// RecordTestResultsPost saves test results.
func RecordTestResultsPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		testDateIDStr := r.PathValue("id")
		testDateID, _ := strconv.ParseInt(testDateIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		// Verify test date belongs to course
		var runCourseID int64
		err := db.QueryRow(`SELECT cr.course_id FROM test_dates td JOIN course_runs cr ON cr.id = td.course_run_id WHERE td.id = ?`, testDateID).Scan(&runCourseID)
		if err != nil || runCourseID != course.ID {
			http.NotFound(w, r)
			return
		}

		// Parse form: reg_ID_attended, reg_ID_points, reg_ID_passed, reg_ID_notes
		// Get all registration IDs for this test date
		rows, err := db.Query(`SELECT id FROM test_registrations WHERE test_date_id = ?`, testDateID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var regIDs []int64
		for rows.Next() {
			var id int64
			rows.Scan(&id)
			regIDs = append(regIDs, id)
		}

		for _, regID := range regIDs {
			key := strconv.FormatInt(regID, 10)
			attended := r.FormValue("attended_"+key) == "1"
			percentageStr := r.FormValue("percentage_"+key)
			passedStr := r.FormValue("passed_"+key)
			notes := r.FormValue("notes_"+key)

			var percentage *float64
			if percentageStr != "" {
				p, err := strconv.ParseFloat(percentageStr, 64)
				if err == nil {
					// Validate range 0-100
					if p < 0 || p > 100 {
						SetFlash(w, FlashMessage{Type: "error", Message: "Score must be between 0 and 100 (percentage)."})
						http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
						return
					}
					percentage = &p
				}
			}
			var passed *bool
			if passedStr == "1" {
				t := true
				passed = &t
			} else if passedStr == "0" {
				f := false
				passed = &f
			}

			_, err := db.Exec(`
				INSERT INTO test_results (test_registration_id, attended, percentage, passed, notes, recorded_by_id)
				VALUES (?, ?, ?, ?, ?, ?)
				ON CONFLICT(test_registration_id) DO UPDATE SET
					attended = excluded.attended,
					percentage = excluded.percentage,
					passed = excluded.passed,
					notes = excluded.notes,
					recorded_at = CURRENT_TIMESTAMP,
					recorded_by_id = excluded.recorded_by_id`,
				regID, boolToInt(attended), percentage, passed, notes, user.ID)
			if err != nil {
				// Log but continue
				_ = err
			}
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Results saved."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
	}
}

func nullIntToStr(n sql.NullInt64) string {
	if !n.Valid {
		return ""
	}
	return strconv.FormatInt(n.Int64, 10)
}

func nullFloatToStr(n sql.NullFloat64) string {
	if !n.Valid {
		return ""
	}
	// Use format that removes trailing zeros
	s := strconv.FormatFloat(n.Float64, 'f', -1, 64)
	return s
}

func nullIntToBool(n sql.NullInt64) string {
	if !n.Valid {
		return ""
	}
	if n.Int64 == 1 {
		return "Yes"
	}
	return "No"
}

func boolToInt(b bool) int {
	if b {
		return 1
	}
	return 0
}

// ---------------------------------------------------------------------------
// Course-run CRUD wrappers that extract params from URL path directly.
// These avoid Go mux PathValue dependency, used for routes that conflict
// with the standard pattern matching (new/ literal vs {id} variable).
// ---------------------------------------------------------------------------

// courseRunPathInfo parses course-run route information from request path.
func courseRunPathInfo(r *http.Request) (slug string, runID string, action string, hasTrailingSlash bool) {
	path := r.URL.Path
	hasTrailingSlash = strings.HasSuffix(path, "/") && len(path) > 1

	parts := strings.Split(strings.TrimPrefix(path, "/courses/"), "/")
	if len(parts) < 5 || parts[0] == "" || parts[1] != "instructor" || parts[2] != "courseruns" {
		return "", "", "", hasTrailingSlash
	}

	slug = parts[0]
	runParts := parts[3:] // segments after /instructor/courseruns/

	if len(runParts) == 0 {
		return slug, "", "list", hasTrailingSlash
	}

	switch runParts[0] {
	case "new":
		return slug, "", "create", hasTrailingSlash
	default:
		runID = runParts[0]
		if len(runParts) >= 2 {
			action = runParts[1]
		}
		return slug, runID, action, hasTrailingSlash
	}
}

// CourseRunRouter handles ALL course-run requests via a single handler.
// Returns nil if the path doesn't match any course-run pattern (caller should 404).
func CourseRunRouter(db *sql.DB, renderer TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug, runID, action, hasSlash := courseRunPathInfo(r)
		if slug == "" || action == "" {
			http.NotFound(w, r)
			return
		}

		method := r.Method
		switch action {
		case "list":
			if !hasSlash {
				ManageCourseRuns(db, renderer).ServeHTTP(w, r)
				return
			}
			// has trailing slash /courseruns/ → redirect to bare form  
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusSeeOther)

		case "create":
			if !hasSlash { http.NotFound(w, r); return } // need trailing slash
			switch method {
			case http.MethodPost:
				CourseRunCreatePost(db, slug).ServeHTTP(w, r)
			case http.MethodGet:
				CourseRunCreateGet(db, renderer, slug).ServeHTTP(w, r)
			default:
				http.NotFound(w, r)
			}

		case "edit":
			if !hasSlash { http.NotFound(w, r); return } // /{id}/edit/
			switch method {
			case http.MethodPost:
				CourseRunEditPost(db, slug, runID).ServeHTTP(w, r)
			case http.MethodGet:
				CourseRunEditGet(db, renderer, slug, runID).ServeHTTP(w, r)
			default:
				http.NotFound(w, r)
			}

		case "schedule":
			if method != http.MethodGet { http.NotFound(w, r); return }
			CourseRunScheduleRouter(db, renderer, slug, runID).ServeHTTP(w, r)

		case "testdates":
			if method != http.MethodGet { http.NotFound(w, r); return }
			CourseRunTestDatesRouter(db, renderer, slug, runID).ServeHTTP(w, r)

		case "create-test-dates":
			if !hasSlash { http.NotFound(w, r); return } // /{id}/create-test-dates/
			switch method {
			case http.MethodPost:
				CourseRunCreateTestDatesPost(db, slug, runID).ServeHTTP(w, r)
			case http.MethodGet:
				CourseRunCreateTestDatesGet(db, renderer, slug, runID).ServeHTTP(w, r)
			default:
				http.NotFound(w, r)
			}

		default:
			http.NotFound(w, r)
			return
		}
	}
}

// CourseRunCreateGet shows the create course run form.
func CourseRunCreateGet(db *sql.DB, renderer TemplateRenderer, slug string) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		flash := ConsumeFlash(w, r)
		course, cu := checkInstructorForSlug(db, slug, user.ID)
		if course == nil {
			http.NotFound(w, r)
			return
		}

		candidates, err := loadInstructorCandidates(db, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		
		renderer.Render(w, "courses/courserun_create.html", PageData{
			User: user, Course: course, CourseUser: cu, Flash: flash, ActiveTab: "instructor",
			Data: map[string]any{"Instructors": candidates},
		})
	}
}

// CourseRunCreatePost creates a new course run.
func CourseRunCreatePost(db *sql.DB, slug string) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		course, _ := checkInstructorForSlug(db, slug, user.ID)
		if course == nil { return }

		r.ParseForm()
		title := strings.TrimSpace(r.FormValue("title"))
		semester := strings.TrimSpace(r.FormValue("semester"))
		studyProgram := strings.TrimSpace(r.FormValue("study_program"))
		courseLevel := strings.TrimSpace(r.FormValue("course_level"))
		instructorIdxStr := r.FormValue("instructor")
		status := strings.TrimSpace(r.FormValue("status"))
		startDate := strings.TrimSpace(r.FormValue("start_date"))
		endDate := strings.TrimSpace(r.FormValue("end_date"))
		weeksStr := r.FormValue("weeks")
		testCountStr := r.FormValue("test_date_count")

		if title == "" || startDate == "" || endDate == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "Title, start date and end date are required."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new/", http.StatusFound)
			return
		}

		if status == "" { status = "active" }

		// Validate semester format unless demo
		semesterValid := true
		if !strings.EqualFold(status, "demo") && semester != "" {
			if !reSemesterFormat.MatchString(semester) {
				SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new/", http.StatusFound)
				return
			}
		}

		weeks := 12; testDateCount := 6
		if w, err := strconv.Atoi(weeksStr); err == nil && w >= 1 { weeks = w }
		if t, err := strconv.Atoi(testCountStr); err == nil && t >= 0 { testDateCount = t }

		var instructorID *int64
		if instructorIdxStr != "" {
			if instID, err := strconv.ParseInt(instructorIdxStr, 10, 64); err == nil && instID > 0 {
				instructorID = &instID
			}
		}

		var semesterPtr, studyProgramPtr, courseLevelPtr *string
		if semester != "" && (semesterValid || strings.EqualFold(status, "demo")) { semesterPtr = &semester }
		if studyProgram != "" { studyProgramPtr = &studyProgram }
		if courseLevel != "" { courseLevelPtr = &courseLevel }

		_, err := db.Exec(`
			INSERT INTO course_runs (course_id, title, start_date, end_date, weeks, test_date_count,
			                       semester, study_program, course_level, instructor_id, status)
			VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
			course.ID, title, startDate, endDate, weeks, testDateCount,
			semesterPtr, studyProgramPtr, courseLevelPtr, instructorID, strings.ToLower(status))
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Error creating course run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new/", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
	}
}

// CourseRunEditGet shows the edit course run form.
func CourseRunEditGet(db *sql.DB, renderer TemplateRenderer, slug string, runIDStr string) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)
		course, cu := checkInstructorForSlug(db, slug, user.ID)
		if course == nil { return }

		var run models.CourseRun
		var excludedJSON, semester, studyProgram, courseLevel sql.NullString
		var instructorID sql.NullInt64
		
		err := db.QueryRow(`
			SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks,
			       test_date_count, enrollment_open, semester, study_program, course_level,
			       instructor_id, status
			FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(
			&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.EndDate,
			&run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
			&semester, &studyProgram, &courseLevel, &instructorID, &run.Status)
		if err != nil { http.NotFound(w, r); return }

		if excludedJSON.Valid { json.Unmarshal([]byte(excludedJSON.String), &run.ExcludedWeeks) }
		if semester.Valid && semester.String != "" { run.Semester = &semester.String }
		if studyProgram.Valid && studyProgram.String != "" { run.StudyProgram = &studyProgram.String }
		if courseLevel.Valid && courseLevel.String != "" { run.CourseLevel = &courseLevel.String }
		if instructorID.Valid { run.InstructorID = &instructorID.Int64 }

		candidates, _ := loadInstructorCandidates(db, course.ID)
		
		renderer.Render(w, "courses/courserun_edit.html", PageData{
			User: user, Course: course, CourseUser: cu, Flash: flash, ActiveTab: "instructor",
			Data: map[string]any{"Run": run, "Instructors": candidates},
		})
	}
}

// CourseRunEditPost updates a course run.
func CourseRunEditPost(db *sql.DB, slug string, runIDStr string) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		course, _ := checkInstructorForSlug(db, slug, user.ID)
		if course == nil { return }

		// Verify run belongs to course
		var existingStatus string
		err := db.QueryRow(`SELECT status FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(&existingStatus)
		if err != nil { http.NotFound(w, r); return }

		r.ParseForm()
		title := strings.TrimSpace(r.FormValue("title"))
		semester := strings.TrimSpace(r.FormValue("semester"))
		studyProgram := strings.TrimSpace(r.FormValue("study_program"))
		courseLevel := strings.TrimSpace(r.FormValue("course_level"))
		instructorIdxStr := r.FormValue("instructor")
		newStatus := strings.TrimSpace(r.FormValue("status"))
		startDate := strings.TrimSpace(r.FormValue("start_date"))
		endDate := strings.TrimSpace(r.FormValue("end_date"))
		weeksStr := r.FormValue("weeks")
		testCountStr := r.FormValue("test_date_count")

		if title == "" || startDate == "" || endDate == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "Title, start date and end date are required."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit/", http.StatusFound)
			return
		}

		if newStatus == "" { newStatus = existingStatus }

		// Validate semester format unless demo
		if !strings.EqualFold(newStatus, "demo") && semester != "" {
			if !reSemesterFormat.MatchString(semester) {
				SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit/", http.StatusFound)
				return
			}
		}

		weeks := 12; testDateCount := 6
		if w, err := strconv.Atoi(weeksStr); err == nil && w >= 1 { weeks = w }
		if t, err := strconv.Atoi(testCountStr); err == nil && t >= 0 { testDateCount = t }

		var instructorID *int64
		if instructorIdxStr != "" {
			if instID, err := strconv.ParseInt(instructorIdxStr, 10, 64); err == nil && instID > 0 {
				instructorID = &instID
			}
		}

		var semesterPtr, studyProgramPtr, courseLevelPtr *string
		if semester != "" { semesterPtr = &semester }
		if studyProgram != "" { studyProgramPtr = &studyProgram }
		if courseLevel != "" { courseLevelPtr = &courseLevel }

		_, err = db.Exec(`
			UPDATE course_runs SET title = ?, start_date = ?, end_date = ?, weeks = ?,
			                     test_date_count = ?, semester = ?, study_program = ?,
			                     course_level = ?, instructor_id = ?, status = ?
			WHERE id = ? AND course_id = ?`,
			title, startDate, endDate, weeks, testDateCount,
			semesterPtr, studyProgramPtr, courseLevelPtr, instructorID, strings.ToLower(newStatus), runID, course.ID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Error updating course run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit/", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
	}
}

// CourseRunScheduleRouter shows the week schedule.
func CourseRunScheduleRouter(db *sql.DB, renderer TemplateRenderer, slug string, runIDStr string) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)
		course, cu := checkInstructorForSlug(db, slug, user.ID)
		if course == nil { return }

		var run models.CourseRun
		var excludedJSON sql.NullString
		err := db.QueryRow(`SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(
			&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.EndDate, &run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen)
		if err != nil { http.NotFound(w, r); return }
		if excludedJSON.Valid { json.Unmarshal([]byte(excludedJSON.String), &run.ExcludedWeeks) }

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
		if err != nil { http.Error(w, "schedule error", http.StatusInternalServerError); return }

		renderer.Render(w, "courses/course_run_schedule.html", PageData{
			User: user, Course: course, CourseUser: cu, Flash: flash, ActiveTab: "instructor",
			Data: map[string]any{"Run": run, "Weeks": weeks},
		})
	}
}

// CourseRunTestDatesRouter shows the test dates list for a run.
func CourseRunTestDatesRouter(db *sql.DB, renderer TemplateRenderer, slug string, runIDStr string) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)
		course, cu := checkInstructorForSlug(db, slug, user.ID)
		if course == nil { return }

		var run models.CourseRun
		err := db.QueryRow(`SELECT id, course_id, title, start_date FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(
			&run.ID, &run.CourseID, &run.Title, &run.StartDate)
		if err != nil { http.NotFound(w, r); return }

		type TestDateItem struct { models.TestDate; RegistrationCount int }
		tdRows, _ := db.Query(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, runID)
		var testDates []TestDateItem
		if tdRows != nil {
			for tdRows.Next() {
				var td TestDateItem
				tdRows.Scan(&td.ID, &td.CourseRunID, &td.ScheduledAt, &td.RegistrationDeadline)
				db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ?`, td.ID).Scan(&td.RegistrationCount)
				testDates = append(testDates, td)
			}
			tdRows.Close()
		}

		renderer.Render(w, "courses/courserun_testdates.html", PageData{
			User: user, Course: course, CourseUser: cu, Flash: flash, ActiveTab: "instructor",
			Data: map[string]any{"Run": run, "TestDates": testDates},
		})
	}
}

// CourseRunCreateTestDatesGet shows the test date generation form.
func CourseRunCreateTestDatesGet(db *sql.DB, renderer TemplateRenderer, slug string, runIDStr string) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)
		course, cu := checkInstructorForSlug(db, slug, user.ID)
		if course == nil { return }

		var run models.CourseRun
		err := db.QueryRow(`SELECT id, course_id, title, start_date, test_date_count FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(
			&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.TestDateCount)
		if err != nil { http.NotFound(w, r); return }

		tdRows, _ := db.Query(`SELECT id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at`, runID)
		var existing []models.TestDate
		if tdRows != nil {
			for tdRows.Next() {
				var td models.TestDate
				tdRows.Scan(&td.ID, &td.ScheduledAt, &td.RegistrationDeadline)
				existing = append(existing, td)
			}
			tdRows.Close()
		}

		renderer.Render(w, "courses/create_test_dates.html", PageData{
			User: user, Course: course, CourseUser: cu, Flash: flash, ActiveTab: "instructor",
			Data: map[string]any{"Run": run, "ExistingDates": existing},
		})
	}
}

// CourseRunCreateTestDatesPost generates test dates for a run.
func CourseRunCreateTestDatesPost(db *sql.DB, slug string, runIDStr string) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		course, _ := checkInstructorForSlug(db, slug, user.ID)
		if course == nil { return }

		var run models.CourseRun
		err := db.QueryRow(`SELECT id, course_id, test_date_count FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(&run.ID, &run.CourseID, &run.TestDateCount)
		if err != nil { http.NotFound(w, r); return }

		r.ParseForm()
		firstDateStr := r.FormValue("first_date")
		firstTimeStr := r.FormValue("first_time")
		intervalWeeksStr := r.FormValue("interval")
		numberOfTestsStr := r.FormValue("number_of_tests")
		skipDatesStr := r.FormValue("skip_dates")
		removeExisting := r.FormValue("remove_existing") == "1"

		if firstDateStr == "" || firstTimeStr == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "First date and time are required."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/create-test-dates/", http.StatusFound)
			return
		}

		intervalWeeks := 1
		if w, err := strconv.Atoi(intervalWeeksStr); err == nil && w >= 1 { intervalWeeks = w }
		if numberOfTests, err := strconv.Atoi(numberOfTestsStr); err == nil && numberOfTests > 0 { run.TestDateCount = numberOfTests }

		berlin, _ := time.LoadLocation("Europe/Berlin")
		firstDateTime, err := time.ParseInLocation("2006-01-02 15:04", firstDateStr+" "+firstTimeStr, berlin)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid date/time format."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/create-test-dates/", http.StatusFound)
			return
		}

		skipSet := make(map[string]bool)
		if skipDatesStr != "" {
			for _, d := range strings.Split(skipDatesStr, ",") {
				skipSet[strings.TrimSpace(d)] = true
			}
		}

		if removeExisting {
			db.Exec(`DELETE FROM test_dates WHERE course_run_id = ? AND id NOT IN (SELECT test_date_id FROM test_registrations)`, runID)
		}

		count := run.TestDateCount; generated := 0; current := firstDateTime
		for generated < count {
			dateKey := current.Format("2006-01-02")
			if !skipSet[dateKey] {
				deadline := time.Date(current.Year(), current.Month(), current.Day(), 0, 0, 0, 0, berlin).AddDate(0, 0, -1)
				db.Exec(`INSERT INTO test_dates (course_run_id, scheduled_at, registration_deadline) VALUES (?, ?, ?)`, runID, current, deadline)
				generated++
			}
			current = current.AddDate(0, 0, intervalWeeks*7)
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Created %d test dates.", generated)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
	}
}

// checkInstructorForSlug verifies user has instructor access to the given course slug.
func checkInstructorForSlug(db *sql.DB, slug string, userID int64) (*models.Course, *models.CourseUser) {
	course, cu, err := LoadCourseAndCourseUser(db, slug, userID)
	if err != nil || course == nil {
		return nil, nil
	}
	if cu == nil || !cu.IsInstructor {
		http.Error(http.ResponseWriter(nil), "forbidden", http.StatusForbidden) // Can't access w here
		return nil, nil
	}
	return course, cu
}

// Semester format regex
var reSemesterFormat = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

// loadInstructorCandidates returns staff users + course instructors.
func loadInstructorCandidates(db *sql.DB, courseID int64) ([]models.User, error) {
	rows, err := db.Query(`
		SELECT u.id, u.email, u.username, u.password, u.first_name, u.last_name,
		       u.is_staff, u.is_superuser, u.is_active, u.date_joined
		FROM users u WHERE u.is_staff = 1
		UNION
		SELECT u.id, u.email, u.username, u.password, u.first_name, u.last_name,
		       u.is_staff, u.is_superuser, u.is_active, u.date_joined
		FROM users u JOIN course_users cu ON cu.user_id = u.id
		WHERE cu.course_id = ? AND cu.is_instructor = 1
		ORDER BY u.username ASC`, courseID)
	if err != nil { return nil, err }
	defer rows.Close()

	var users []models.User
	for rows.Next() {
		var u models.User
		rows.Scan(&u.ID, &u.Email, &u.Username, &u.Password, &u.FirstName, &u.LastName,
			&u.IsStaff, &u.IsSuperuser, &u.IsActive, &u.DateJoined)
		users = append(users, u)
	}
	return users, rows.Err()
}

func courseRunStatusLabel(status string) string {
	switch strings.ToLower(status) {
	case "active": return "Active"
	case "completed": return "Completed"
	case "demo": return "Demo"
	default: return status
	}
}

// RegisterCourseRunRouter registers all course-run routes on the mux.
// Avoids Go 1.22 mux conflicts between "new/" and "{id}/edit/" by using only
// two patterns: exact match for bare /courseruns, subtree pattern for everything under /.
func RegisterCourseRunRouter(mux *http.ServeMux, db *sql.DB, renderer TemplateRenderer) {
	router := CourseRunRouter(db, renderer)

	// Pattern 1: Exact match for /courseruns (no trailing slash) — list page.
	mux.HandleFunc("GET /courses/{slug}/instructor/courseruns", router.ServeHTTP)
	mux.HandleFunc("POST /courses/{sgi}/instructor/courseruns", router.ServeHTTP)

	// Pattern 2: Subtree pattern for everything under /courseruns/ (with trailing slash).
	// This catches /new/,/{runID}/edit/,/{runID}/create-test-dates/, etc.
	// The subtree "/" suffix means it matches any path starting with the prefix.
	mux.HandleFunc("GET /courses/{slug}/instructor/courseruns/", router.ServeHTTP)
	mux.HandleFunc("POST /courses/{sgi}/instructor/courseruns/", router.ServeHTTP)
}
