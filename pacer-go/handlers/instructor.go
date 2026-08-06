package handlers

import (
	"database/sql"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"net/http"
	"strconv"
	"strings"
	"regexp"
	"time"
	"sort"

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

// (removed getInstructorNamesMap function)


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

		statusFilter := strings.TrimSpace(r.URL.Query().Get("status"))
		scope := strings.TrimSpace(r.URL.Query().Get("scope"))

		allRunsQuery := `
			SELECT id, course_id, title, semester, study_program, course_level, instructor_id, status, start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open
			FROM course_runs WHERE course_id = ? ORDER BY start_date ASC`
		rows, err := db.Query(allRunsQuery, course.ID)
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
			Run              models.CourseRun
			InstructorName   string
			EnrollmentCount int
			TestDates       []TestDateItem
			TestDateCount   int // total count of test dates for this run
		}

		var runItems []RunItem

		isActiveFilter := statusFilter == "active"
		isCompletedFilter := statusFilter == "completed"
		isDemoFilter := statusFilter == "demo"
		isMyRun := scope == "my_runs"

		for rows.Next() {
			var item RunItem
			var excludedJSON string
			if err := rows.Scan(
				&item.Run.ID, &item.Run.CourseID, &item.Run.Title,
				&item.Run.Semester, &item.Run.StudyProgram, &item.Run.CourseLevel,
				&item.Run.InstructorID, &item.Run.Status,
				&item.Run.StartDate, &item.Run.EndDate,
				&item.Run.Weeks, &excludedJSON, &item.Run.TestDateCount, &item.Run.EnrollmentOpen,
			); err != nil {
				continue
			}
			json.Unmarshal([]byte(excludedJSON), &item.Run.ExcludedWeeks)

			// Count test dates for this run.
			item.TestDateCount = 0
			tdRows, _ := db.Query(`SELECT COUNT(*) FROM test_dates WHERE course_run_id = ?`, item.Run.ID)
			if tdRows != nil {
				var cnt int
				if tdRows.Next() {
					tdRows.Scan(&cnt)
				}
				tdRows.Close()
				item.TestDateCount = cnt
			}

			// Count enrollments.
			item.EnrollmentCount = 0
			enrollRow := db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ?`, item.Run.ID)
			enrollRow.Scan(&item.EnrollmentCount)

			// Look up instructor username if set.
			if item.Run.InstructorID != nil {
				var uname string
				if err2 := db.QueryRow(`SELECT username FROM users WHERE id=?`, *item.Run.InstructorID).Scan(&uname); err2 == nil {
					item.InstructorName = uname
				}
			}

			// Apply status filter.
			if isActiveFilter && item.Run.Status != "active" {
				continue
			}
			if isCompletedFilter && item.Run.Status != "completed" {
				continue
			}
			if isDemoFilter && item.Run.Status != "demo" {
				continue
			}

			// Apply scope filter.
			if isMyRun && (item.Run.InstructorID == nil || *item.Run.InstructorID != user.ID) {
				continue
			}

			runItems = append(runItems, item)
		}

		// Sort: semester descending (with unset last), study program ascending, course level ascending.
		sort.Slice(runItems, func(i, j int) bool {
			rI := runItems[i].Run
			rJ := runItems[j].Run

			if rI.Semester == "" && rJ.Semester != "" {
				return false
			}
			if rJ.Semester == "" && rI.Semester != "" {
				return true
			}
			if rI.Semester > rJ.Semester || rI.Semester == "" && rJ.Semester == "" {
				if rI.Semester < rJ.Semester {
					return false
				}
			}

			if rI.StudyProgram < rJ.StudyProgram {
				return true
			} else if rI.StudyProgram > rJ.StudyProgram {
				return false
			}

			if rI.CourseLevel < rJ.CourseLevel {
				return true
			} else if rI.CourseLevel > rJ.CourseLevel {
				return false
			}
			return false
		})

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
			       res.attended, res.score, res.passed, res.notes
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
			var score sql.NullFloat64
			var passed sql.NullInt64
			var notes sql.NullString
			rows.Scan(&email, &firstName, &lastName, &testTitle, &testNum,
				&registeredAt, &attended, &score, &passed, &notes)

			cw.Write([]string{
				email, firstName, lastName, testTitle, strconv.Itoa(testNum),
				registeredAt.Format("2006-01-02 15:04"),
				nullIntToStr(attended), nullFloatToStr(score),
				nullIntToBool(passed), notes.String,
			})
		}
		cw.Flush()
	}
}

func nullFloatToStr(n sql.NullFloat64) string {
	if !n.Valid {
		return ""
	}
	return strconv.FormatFloat(n.Float64, 'f', -1, 64)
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
			       res.id, res.attended, res.score, res.passed, res.notes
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
			var resScore sql.NullFloat64
			var resNotes sql.NullString
			rows.Scan(
				&row.Reg.ID, &row.Reg.UserID, &row.Reg.TestID, &row.Reg.TestDateID,
				&row.User.Email, &row.User.FirstName, &row.User.LastName,
				&row.Test.ID, &row.Test.RunningNumber, &row.Test.Title,
				&resID, &resAttended, &resScore, &resPassed, &resNotes,
			)
			if resID.Valid {
				res := &models.TestResult{
					ID:                 resID.Int64,
					TestRegistrationID: row.Reg.ID,
					Attended:           resAttended.Int64 == 1,
					Notes:              resNotes.String,
				}
				if resScore.Valid {
					score := resScore.Float64
					res.Score = &score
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

// formParseError represents an error that occurred while parsing form input for a single result.
type testResultFormData struct {
	regID    int64
	key      string
	attended bool
	score    *float64
	passed   *bool
	notes    string
	errMsg   string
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

		// Parse form: reg_ID_attended, reg_ID_score, reg_ID_passed, reg_ID_notes
		rows, err := db.Query(`SELECT id FROM test_registrations WHERE test_date_id = ?`, testDateID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var formResults []testResultFormData
		for rows.Next() {
			var id int64
			rows.Scan(&id)
			k := strconv.FormatInt(id, 10)
			
			f := testResultFormData{
				regID:    id,
				key:      k,
				attended: r.FormValue("attended_"+k) == "1",
				notes:    r.FormValue("notes_"+k),
			}

			// Parse score with validation
			scoreStr := r.FormValue("score_"+k)
			if scoreStr != "" {
				s, err := strconv.ParseFloat(scoreStr, 64)
				if err == nil {
					if s < 0 || s > 100 {
						// Reject out-of-range but keep other fields
						f.errMsg = fmt.Sprintf("Student %s: Score %.2f is outside the valid range 0-100. Only score was rejected; attended/notes were saved.", k, s)
					} else {
						f.score = &s
					}
				}
				// Invalid float → score stays nil (no valid score entered)
			}

			// Parse passed
			passedStr := r.FormValue("passed_"+k)
			if passedStr == "1" {
				t := true
				f.passed = &t
			} else if passedStr == "0" {
				pVal := false
				f.passed = &pVal
			}

			formResults = append(formResults, f)
		}

		var errors []string
		for _, fr := range formResults {
			err := saveSingleResult(db, fr, user.ID)
			if err != nil {
				// Log but continue with other students
				_ = err
			}
			if fr.errMsg != "" {
				errors = append(errors, fr.errMsg)
			}
		}

		if len(errors) > 0 {
			combinedErrors := "Results partially saved."
			for _, e := range errors {
				combinedErrors += " " + e
			}
			SetFlash(w, FlashMessage{Type: "error", Message: combinedErrors})
		} else if len(formResults) > 0 {
			SetFlash(w, FlashMessage{Type: "success", Message: "Results saved."})
		}
		http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
	}
}

// saveSingleResult saves a single test result, only including fields that were actually provided.
func saveSingleResult(db *sql.DB, fr testResultFormData, recordedByID int64) error {
	// Build dynamic columns and values for INSERT
	var insertCols []string
	var insertVals []any
	
	insertCols = append(insertCols, "test_registration_id")
	insertVals = append(insertVals, fr.regID)

	insertCols = append(insertCols, "attended")
	insertVals = append(insertVals, boolToInt(fr.attended))

	// Always include score so the INSERT works (we'll use COALESCE for unchanged scores)
	if fr.score != nil {
		insertCols = append(insertCols, "score")
		insertVals = append(insertVals, *fr.score)
	} else {
		// Insert NULL but handle via excluded to not overwrite existing
		insertCols = append(insertCols, "score")
		insertVals = append(insertVals, nil)
	}

	insertCols = append(insertCols, "passed")
	if fr.passed != nil {
		p := 0
		if *fr.passed {
			p = 1
		}
		insertVals = append(insertVals, p)
	} else {
		insertVals = append(insertVals, nil)
	}

	insertCols = append(insertCols, "notes")
	insertVals = append(insertVals, fr.notes)

	insertCols = append(insertCols, "recorded_at", "recorded_by_id")
	insertVals = append(insertVals, time.Now(), recordedByID)

	// Build dynamic SET clause for ON CONFLICT - only update non-nil fields
	var setClauses []string
	if fr.score != nil {
		setClauses = append(setClauses, "score = excluded.score")
	} else {
		setClauses = append(setClauses, "score = test_results.score") // keep existing
	}

	if fr.passed != nil {
		setClauses = append(setClauses, "passed = excluded.passed")
	} else {
		setClauses = append(setClauses, "passed = test_results.passed") // keep existing
	}
	
	setClauses = append(setClauses, "attended = excluded.attended")
	setClauses = append(setClauses, "notes = excluded.notes")
	setClauses = append(setClauses, "recorded_at = CURRENT_TIMESTAMP")
	setClauses = append(setClauses, "recorded_by_id = excluded.recorded_by_id")

	placeholders := make([]string, len(insertCols))
	for i := range placeholders {
		placeholders[i] = "?"
	}

	sql := fmt.Sprintf(
		"INSERT INTO test_results (%s) VALUES (%s) "+
			"ON CONFLICT(test_registration_id) DO UPDATE SET %s",
		strings.Join(insertCols, ", "),
		strings.Join(placeholders, ", "),
		strings.Join(setClauses, ", "),
	)

	_, err := db.Exec(sql, insertVals...)
	return err
}

func nullIntToStr(n sql.NullInt64) string {
	if !n.Valid {
		return ""
	}
	return strconv.FormatInt(n.Int64, 10)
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

// NewCourseRun handles GET (form) and POST (submission) for creating a course run.
func NewCourseRun(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if r.Method != http.MethodPost && r.Method != "HEAD" {
			tmpl.Render(w, "courses/course_run_form.html", PageData{
				User:       MustGetUser(r),
				Course:     course, CourseUser: cu,
				Flash:      ConsumeFlash(w, r),
				ActiveTab:  "instructor",
				Data: map[string]any{"Instructors": fetchInstructorsForCourse(db, course.ID)},
			})
			return
		}

		if err := r.ParseForm(); err != nil {
			http.NotFound(w, r)
			return
		}

		title := strings.TrimSpace(r.FormValue("title"))
		if title == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "Title is required."})
			tmpl.Render(w, "courses/course_run_form.html", PageData{
				User: MustGetUser(r), Course: course, CourseUser: cu,
				Flash: ConsumeFlash(w, r), ActiveTab: "instructor",
				Data: map[string]any{"Instructors": fetchInstructorsForCourse(db, course.ID)},
			})
			return
		}

		sem := strings.TrimSpace(r.FormValue("semester"))
		statusVal := r.FormValue("status")
		if statusVal == "" {
			statusVal = "active"
		}

		if statusVal != "demo" && sem != "" {
			re := regexp.MustCompile(`^\d{4}-(SS|WS)$`)
			if !re.MatchString(sem) {
				SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
				tmpl.Render(w, "courses/course_run_form.html", PageData{
					User: MustGetUser(r), Course: course, CourseUser: cu,
					Flash: ConsumeFlash(w, r), ActiveTab: "instructor",
					Data: map[string]any{"Instructors": fetchInstructorsForCourse(db, course.ID)},
				})
				return
			}
		}

		sProg := r.FormValue("study_program")
		cLevel := r.FormValue("course_level")
		sd := strings.TrimSpace(r.FormValue("start_date"))
		ed := strings.TrimSpace(r.FormValue("end_date"))

		if sd == "" || ed == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "Start date and end date are required."})
			tmpl.Render(w, "courses/course_run_form.html", PageData{
				User: MustGetUser(r), Course: course, CourseUser: cu,
				Flash: ConsumeFlash(w, r), ActiveTab: "instructor",
				Data: map[string]any{"Instructors": fetchInstructorsForCourse(db, course.ID)},
			})
			return
		}

		var instrPtr *int64
		if iv := r.FormValue("instructor"); iv != "" {
			if id, err2 := strconv.ParseInt(iv, 10, 64); err2 == nil {
				instrPtr = &id
			}
		}

		_, dbErr := db.Exec(
			`INSERT INTO course_runs (course_id,title,semester,study_program,course_level,instructor_id,status,start_date,end_date)
			 VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9)`,
			course.ID, title, sem, sProg, cLevel, instrPtr, statusVal, sd, ed,
		)
		if dbErr != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/", http.StatusFound)
	}
}

// EditCourseRun handles GET (form) and POST (submission) for editing a course run.
func EditCourseRun(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		var cr models.CourseRun
		var excl string
		err := db.QueryRow(`SELECT id,course_id,title,semester,study_program,course_level,instructor_id,status,start_date,end_date,excluded_weeks FROM course_runs WHERE id=?1 AND course_id=?2`,
			runID, course.ID).Scan(
			&cr.ID, &cr.CourseID, &cr.Title, &cr.Semester, &cr.StudyProgram,
			&cr.CourseLevel, &cr.InstructorID, &cr.Status, &cr.StartDate, &cr.EndDate, &excl,
		)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		if r.Method == http.MethodPost {
			title := strings.TrimSpace(r.FormValue("title"))
			if title == "" {
				SetFlash(w, FlashMessage{Type: "error", Message: "Title is required."})
				showEditForm(db, tmpl, w, r, flashFrom(r), cr, course, cu)
				return
			}

			sem := strings.TrimSpace(r.FormValue("semester"))
			sv := r.FormValue("status")
			if sv == "" {
				sv = "active"
			}

			if sv != "demo" && sem != "" {
				re := regexp.MustCompile(`^\d{4}-(SS|WS)$`)
				if !re.MatchString(sem) {
					SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
					showEditForm(db, tmpl, w, r, flashFrom(r), cr, course, cu)
					return
				}
			}

			sProg := r.FormValue("study_program")
			cLevel := r.FormValue("course_level")
			sd := strings.TrimSpace(r.FormValue("start_date"))
			ed := strings.TrimSpace(r.FormValue("end_date"))

			var instrPtr *int64
			if iv := r.FormValue("instructor"); iv != "" {
				if id, err2 := strconv.ParseInt(iv, 10, 64); err2 == nil {
					instrPtr = &id
				}
			}

			_, dbErr := db.Exec(
				`UPDATE course_runs SET title=?,semester=?,study_program=?,course_level=?,instructor_id=?,status=?,start_date=?,end_date=? WHERE id=?`,
				title, sem, sProg, cLevel, instrPtr, sv, sd, ed, runID,
			)
			if dbErr != nil {
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}

			SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/", http.StatusFound)
			return
		}

		showEditForm(db, tmpl, w, r, flashFrom(r), cr, course, cu)
	}
}

func showEditForm(db *sql.DB, t TemplateRenderer, w http.ResponseWriter, r *http.Request,
	flash []FlashMessage, cr models.CourseRun, course *models.Course, cu *models.CourseUser) {
	ds := "active"
	if cr.Status != "" {
		ds = cr.Status
	}
	t.Render(w, "courses/course_run_form.html", PageData{
		User: MustGetUser(r), Course: course, CourseUser: cu,
		Flash: flash, ActiveTab: "instructor",
		Data: map[string]any{
			"Instructors":   fetchInstructorsForCourse(db, course.ID),
			"Run":           cr,
			"DisplayStatus": ds,
		},
	})
}

func flashFrom(r *http.Request) []FlashMessage { return nil }

// fetchInstructorsForCourse returns the union of staff users and course instructors.
func fetchInstructorsForCourse(db *sql.DB, cid int64) []InstructorOption {
	rows, err := db.Query(`
		SELECT DISTINCT u.id, u.username FROM users u
		WHERE u.is_staff=1 OR (
			u.id IN (SELECT cu.user_id FROM course_users cu WHERE cu.course_id=? AND cu.is_instructor=1)
		)
		ORDER BY u.username`, cid)
	if err != nil {
		return nil
	}
	defer rows.Close()
	var result []InstructorOption
	for rows.Next() {
		var id int64; var name string
		rows.Scan(&id, &name)
		result = append(result, InstructorOption{ID: id, Name: name})
	}
	return result
}

type InstructorOption struct {
	ID   int64
	Name string
}

type CourseRunTestDatesItem struct {
	ID                   int64
	ScheduledAt          time.Time
	RegistrationDeadline *time.Time
}

// CourseRunTestDates lists the test-dates page for a course run.
func CourseRunTestDates(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		var crID int64; var runCourseID int64
		err := db.QueryRow(`SELECT id,course_id FROM course_runs WHERE id=?1`, runID).Scan(&crID, &runCourseID)
		if err != nil || runCourseID != course.ID {
			http.NotFound(w, r)
			return
		}

		type tdRow struct {
			ID                   int64
			ScheduledAt          time.Time
			RegDeadline          sql.NullTime
		}
		rows, err := db.Query(`SELECT id,scheduled_at,registration_deadline FROM test_dates WHERE course_run_id=?1 ORDER BY scheduled_at`, runID)
		var dates []CourseRunTestDatesItem
		if err == nil {
			defer rows.Close()
			for rows.Next() {
				var d tdRow
				rows.Scan(&d.ID, &d.ScheduledAt, &d.RegDeadline)
				item := CourseRunTestDatesItem{ID: d.ID, ScheduledAt: d.ScheduledAt}
				if d.RegDeadline.Valid {
					v := d.RegDeadline.Time
					item.RegistrationDeadline = &v
				}
				dates = append(dates, item)
			}
		}

		tmpl.Render(w, "courses/course_run_testdates.html", PageData{
			User: MustGetUser(r), Course: course, CourseUser: cu,
			Flash: ConsumeFlash(w, r), ActiveTab: "instructor",
			Data: map[string]any{"Run": models.CourseRun{ID: crID}, "TestDates": dates},
		})
	}
}
