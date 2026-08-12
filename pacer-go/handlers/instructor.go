package handlers

import (
	"database/sql"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"html/template"
	"math"
	"net/http"
	"strconv"
	"strings"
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

// enrollmentsPermissionMessage is shown to participants who are not
// instructors (and not staff) on a run's enrollments page — both when they
// open it and when they attempt to change an enrollment — so they are told
// why the controls are missing on the page itself, not only after a futile
// attempt.
const enrollmentsPermissionMessage = "Only instructors can change enrollments."

// canManageEnrollments reports whether the user may create or edit a course
// run and enroll, move or remove participants on any of its runs: any
// instructor of the course, or any staff user. There is no fine-grained
// per-run access control — any instructor of the course may act on any run.
func canManageEnrollments(user *models.User, cu *models.CourseUser) bool {
	if user.IsStaff {
		return true
	}
	return cu != nil && cu.IsInstructor
}

// requireEnrollmentManager loads the course and checks that the current user
// may change enrollments (an instructor of the course or a staff user). On
// denial it writes the standard refusal message and redirects to the given
// URL so the user is told why; it returns nil, nil when it has already
// written the response.
func requireEnrollmentManager(w http.ResponseWriter, r *http.Request, db *sql.DB, slug, redirectTo string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil
	}
	if !canManageEnrollments(user, cu) {
		SetFlash(w, FlashMessage{Type: "error", Message: enrollmentsPermissionMessage})
		http.Redirect(w, r, redirectTo, http.StatusFound)
		return nil, nil
	}
	return course, cu
}

// loadRunManagePage loads the course and the current user's role for pages
// whose controls are instructor/staff-only but whose content stays visible to
// course members: the run's enrollments page and the create/edit run forms.
// It writes an error response and returns ok=false when the course does not
// exist or the user is neither a course member nor staff.
func loadRunManagePage(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (course *models.Course, cu *models.CourseUser, canManage bool, ok bool) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil, false, false
	}
	if !user.IsStaff && (cu == nil || (!cu.IsParticipant && !cu.IsInstructor)) {
		http.Error(w, "forbidden", http.StatusForbidden)
		return nil, nil, false, false
	}
	return course, cu, canManageEnrollments(user, cu), true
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

		// Load participants. Staff-role users never appear on any overview,
		// even one they are genuinely enrolled in.
		rows, err := db.Query(`
			SELECT u.id, u.email, u.first_name, u.last_name,
			       cu2.pace, cu2.granted_at
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.course_id = ? AND cu2.is_participant = 1 AND u.is_staff = 0
			ORDER BY u.last_name, u.first_name`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type ParticipantRow struct {
			User        models.User
			Pace        string
			GrantedAt   time.Time
			Status      string
			UnitsDone   int
			TotalUnits  int
			FailedCount int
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

			// Count failed tests: only tests the participant attended and
			// that were graded as a fail. Absent tests and tests awaiting a
			// grade never count, even once their due date has passed.
			tests, err := pc.ComputeTestsWithStatus(p.User.ID, p.Pace)
			if err == nil {
				for _, t := range tests {
					if t.Status == services.StatusFailed {
						p.FailedCount++
					}
				}
			}

			participants = append(participants, p)
		}

		// CSV export
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="participants_%s.csv"`, slug))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Email", "First Name", "Last Name", "Pace", "Units Done", "Total Units", "Failed", "Status"})
			for _, p := range participants {
				cw.Write([]string{
					p.User.Email, p.User.FirstName, p.User.LastName,
					p.Pace,
					strconv.Itoa(p.UnitsDone),
					strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.FailedCount),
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

// ManageCourseRuns shows the course runs list: one sortable, filterable table
// of every run of the course.
func ManageCourseRuns(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		statusFilter := strings.ToLower(strings.TrimSpace(r.URL.Query().Get("status")))
		if statusFilter != "active" && statusFilter != "completed" && statusFilter != "demo" {
			statusFilter = "all"
		}
		scope := strings.ToLower(strings.TrimSpace(r.URL.Query().Get("scope")))
		if scope != "my" {
			scope = "all"
		}

		query := `
			SELECT cr.id, cr.course_id, cr.title, cr.semester, cr.study_program, cr.course_level,
			       cr.instructor_id, u.username, cr.status, cr.start_date, cr.end_date, cr.weeks,
			       cr.excluded_weeks, cr.test_date_count, cr.enrollment_open
			FROM course_runs cr
			LEFT JOIN users u ON u.id = cr.instructor_id
			WHERE cr.course_id = ?`
		args := []any{course.ID}
		if statusFilter != "all" {
			query += ` AND cr.status = ?`
			args = append(args, statusFilter)
		}
		if scope == "my" {
			query += ` AND cr.instructor_id = ?`
			args = append(args, user.ID)
		}
		// Semester descending (newest first), then study program ascending,
		// then course level ascending. Unset semesters sort last.
		query += `
			ORDER BY CASE WHEN cr.semester IS NULL OR cr.semester = '' THEN 1 ELSE 0 END,
			         cr.semester DESC, cr.study_program ASC, cr.course_level ASC`

		rows, err := db.Query(query, args...)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		type RunItem struct {
			Run             models.CourseRun
			TestDateCount   int
			EnrollmentCount int
		}
		var runItems []RunItem
		for rows.Next() {
			var item RunItem
			var excludedJSON string
			var semester, studyProgram, courseLevel sql.NullString
			var instructorID sql.NullInt64
			var username sql.NullString
			if err := rows.Scan(
				&item.Run.ID, &item.Run.CourseID, &item.Run.Title, &semester, &studyProgram, &courseLevel,
				&instructorID, &username, &item.Run.Status, &item.Run.StartDate, &item.Run.EndDate,
				&item.Run.Weeks, &excludedJSON, &item.Run.TestDateCount, &item.Run.EnrollmentOpen,
			); err != nil {
				continue
			}
			item.Run.Semester = semester.String
			item.Run.StudyProgram = studyProgram.String
			item.Run.CourseLevel = courseLevel.String
			if instructorID.Valid {
				id := instructorID.Int64
				item.Run.InstructorID = &id
				if username.Valid {
					item.Run.Instructor = &models.User{ID: id, Username: username.String}
				}
			}
			_ = json.Unmarshal([]byte(excludedJSON), &item.Run.ExcludedWeeks)
			db.QueryRow(`SELECT COUNT(*) FROM test_dates WHERE course_run_id = ?`, item.Run.ID).Scan(&item.TestDateCount)
			// Enrolled counts exclude staff-role users and every enrollment
			// made in a Demo run, so neither leaks into any run's figures.
			if item.Run.Status == "demo" {
				item.EnrollmentCount = 0
			} else {
				db.QueryRow(`
					SELECT COUNT(*) FROM course_run_enrollments cre
					JOIN users u ON u.id = cre.user_id
					WHERE cre.course_run_id = ? AND u.is_staff = 0`, item.Run.ID).Scan(&item.EnrollmentCount)
			}
			runItems = append(runItems, item)
		}
		rows.Close()

		tmpl.Render(w, "courses/manage_course_runs.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"CourseRuns":   runItems,
				"StatusFilter": statusFilter,
				"Scope":        scope,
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

		var run *models.CourseRun
		run, err := loadRunForCourse(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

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

		weeks, err := services.BuildCourseRunSchedule(*run, testDates)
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

// CreateTestDatesForm shows the test date generation form. The form lives on
// the run's test-dates page, so this route simply redirects there.
func CreateTestDatesForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		var exists int
		err := db.QueryRow(`SELECT COUNT(*) FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(&exists)
		if err != nil || exists == 0 {
			http.NotFound(w, r)
			return
		}
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/testdates/", http.StatusFound)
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
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/testdates/", http.StatusFound)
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
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/testdates/", http.StatusFound)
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
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/testdates/", http.StatusFound)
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
		cw.Write([]string{"Email", "First Name", "Last Name", "Test", "Test #", "Registered At", "Attended", "Score (%)", "Passed", "Notes"})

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
			Reg      models.TestRegistration
			User     models.User
			Test     models.Test
			Result   *models.TestResult
			NextTest *models.Test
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
					s := resScore.Float64
					res.Score = &s
				}
				if resPassed.Valid {
					passed := resPassed.Int64 == 1
					res.Passed = &passed
				}
				row.Result = res
			}
			registrations = append(registrations, row)
		}

		// Load the course's tests and participants for the add/change controls.
		tests, err := loadCourseTests(db, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		type ParticipantItem struct {
			User models.User
		}
		partRows, err := db.Query(`
			SELECT u.id, u.email, u.first_name, u.last_name, u.username
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.is_participant = 1 AND u.is_staff = 0
			ORDER BY u.last_name, u.first_name, u.username`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var participants []ParticipantItem
		for partRows.Next() {
			var p ParticipantItem
			if err := partRows.Scan(&p.User.ID, &p.User.Email, &p.User.FirstName, &p.User.LastName, &p.User.Username); err != nil {
				continue
			}
			participants = append(participants, p)
		}
		partRows.Close()

		// Each registration's change control defaults to the participant's next
		// not-yet-passed test; the add control's test select follows the chosen
		// participant via the mapping below.
		pc := services.NewProgressCalculator(db, *course)
		nextTests := make(map[int64]int64)
		for i := range registrations {
			next, err := pc.NextNotYetPassedTest(registrations[i].Reg.UserID)
			if err == nil {
				registrations[i].NextTest = next
			}
		}
		for _, p := range participants {
			next, err := pc.NextNotYetPassedTest(p.User.ID)
			if err == nil && next != nil {
				nextTests[p.User.ID] = next.ID
			}
		}
		nextTestsJSON, err := json.Marshal(nextTests)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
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
				"RunID":         td.CourseRunID,
				"Tests":         tests,
				"Participants":  participants,
				"NextTestsJSON": template.JS(nextTestsJSON),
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

		// Parse form: reg_ID_attended, reg_ID_score, reg_ID_passed, reg_ID_notes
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

		// Validate every submitted score before saving anything: a score
		// outside 0-100 is rejected as a whole so no partial state is stored.
		type resultInput struct {
			regID    int64
			attended int
			score    *float64
			passed   *bool
			notes    string
		}
		var inputs []resultInput
		for _, regID := range regIDs {
			key := strconv.FormatInt(regID, 10)
			attended := boolToInt(r.FormValue("attended_"+key) == "1")
			scoreStr := r.FormValue("score_"+key)
			passedStr := r.FormValue("passed_"+key)
			notes := r.FormValue("notes_"+key)

			var score *float64
			if scoreStr != "" {
				s, err := strconv.ParseFloat(scoreStr, 64)
				if err != nil || math.IsNaN(s) || math.IsInf(s, 0) || s < 0 || s > 100 {
					SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("Score must be a percentage between 0 and 100 (got %q). Results were not saved.", scoreStr)})
					http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
					return
				}
				score = &s
			}
			var passed *bool
			if passedStr == "1" {
				t := true
				passed = &t
			} else if passedStr == "0" {
				f := false
				passed = &f
			}
			inputs = append(inputs, resultInput{regID: regID, attended: attended, score: score, passed: passed, notes: notes})
		}

		for _, in := range inputs {
			_, err = db.Exec(`
				INSERT INTO test_results (test_registration_id, attended, score, passed, notes, recorded_by_id)
				VALUES (?, ?, ?, ?, ?, ?)
				ON CONFLICT(test_registration_id) DO UPDATE SET
					attended = excluded.attended,
					score = excluded.score,
					passed = excluded.passed,
					notes = excluded.notes,
					recorded_at = CURRENT_TIMESTAMP,
					recorded_by_id = excluded.recorded_by_id`,
				in.regID, in.attended, in.score, in.passed, in.notes, user.ID)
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
	return strconv.FormatFloat(n.Float64, 'f', -1, 64)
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

// loadCourseTests loads every test of the course ordered by running number.
func loadCourseTests(db *sql.DB, courseID int64) ([]models.Test, error) {
	rows, err := db.Query(`
		SELECT id, course_id, running_number, title, description, after_unit_id
		FROM tests WHERE course_id = ? ORDER BY running_number ASC`, courseID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var tests []models.Test
	for rows.Next() {
		var t models.Test
		if err := rows.Scan(&t.ID, &t.CourseID, &t.RunningNumber, &t.Title, &t.Description, &t.AfterUnitID); err != nil {
			return nil, err
		}
		tests = append(tests, t)
	}
	return tests, rows.Err()
}

// resolveCourseTest loads a test by id when it belongs to the course,
// returning its title alongside. It returns nil when the id is 0 or the test
// is not a test of the course.
func resolveCourseTest(db *sql.DB, courseID, testID int64) (*models.Test, string) {
	if testID == 0 {
		return nil, ""
	}
	var t models.Test
	err := db.QueryRow(`
		SELECT id, course_id, running_number, title, description, after_unit_id
		FROM tests WHERE id = ? AND course_id = ?`, testID, courseID).
		Scan(&t.ID, &t.CourseID, &t.RunningNumber, &t.Title, &t.Description, &t.AfterUnitID)
	if err != nil {
		return nil, ""
	}
	return &t, t.Title
}

// recordResultsRedirect is the canonical URL to return to after a structural
// change on the record-results page.
func recordResultsRedirect(slug, testDateID string) string {
	return "/courses/" + slug + "/instructor/test-dates/" + testDateID + "/results/"
}

// RecordTestResultsAdd registers a participant of the course for a test on
// this test date (a walk-in). The registration is placed on the test date
// whose page the instructor is on; the test is the one the instructor chose
// or, when none is chosen, the participant's next not-yet-passed test. It
// never creates or alters a score or pass/fail, and it is not blocked by a
// registration deadline or by the test date having already passed.
func RecordTestResultsAdd(db *sql.DB) http.HandlerFunc {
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
		participantID, _ := strconv.ParseInt(r.FormValue("participant_id"), 10, 64)
		testIDStr := strings.TrimSpace(r.FormValue("test_id"))
		var testID int64
		if testIDStr != "" {
			testID, _ = strconv.ParseInt(testIDStr, 10, 64)
		}

		// The test date must belong to this course.
		var runCourseID int64
		err := db.QueryRow(`
			SELECT cr.course_id FROM test_dates td
			JOIN course_runs cr ON cr.id = td.course_run_id
			WHERE td.id = ?`, testDateID).Scan(&runCourseID)
		if err != nil || runCourseID != course.ID {
			http.NotFound(w, r)
			return
		}

		// The participant must be a participant of the course.
		var username string
		var isParticipant int
		err = db.QueryRow(`
			SELECT u.username, cu.is_participant
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.user_id = ?`,
			course.ID, participantID).Scan(&username, &isParticipant)
		if err != nil || isParticipant != 1 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found in this course."})
			http.Redirect(w, r, recordResultsRedirect(slug, testDateIDStr), http.StatusFound)
			return
		}

		// Resolve the test: the instructor's choice, or the participant's next
		// not-yet-passed test when none was chosen.
		test, _ := resolveCourseTest(db, course.ID, testID)
		if test == nil && testID != 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid test."})
			http.Redirect(w, r, recordResultsRedirect(slug, testDateIDStr), http.StatusFound)
			return
		}
		if test == nil {
			pc := services.NewProgressCalculator(db, *course)
			next, err := pc.NextNotYetPassedTest(participantID)
			if err != nil {
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
			if next == nil {
				SetFlash(w, FlashMessage{Type: "error", Message: "No next not-yet-passed test for " + username + " — choose a test."})
				http.Redirect(w, r, recordResultsRedirect(slug, testDateIDStr), http.StatusFound)
				return
			}
			test = next
		}
		testTitle := test.Title

		// Refuse duplicates: the participant is already registered for this
		// test on this date.
		var count int
		err = db.QueryRow(`
			SELECT COUNT(*) FROM test_registrations
			WHERE user_id = ? AND test_id = ? AND test_date_id = ?`,
			participantID, test.ID, testDateID).Scan(&count)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		if count > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already registered for %s on this date.", username, testTitle)})
			http.Redirect(w, r, recordResultsRedirect(slug, testDateIDStr), http.StatusFound)
			return
		}

		_, err = db.Exec(`
			INSERT INTO test_registrations (user_id, test_id, test_date_id)
			VALUES (?, ?, ?)`, participantID, test.ID, testDateID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not add participant."})
			http.Redirect(w, r, recordResultsRedirect(slug, testDateIDStr), http.StatusFound)
			return
		}
		services.LogActivity(db, user.ID, course.ID, "TEST_REGISTER", "test", test.ID, nil)
		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Registered %s for %s.", username, testTitle)})
		http.Redirect(w, r, recordResultsRedirect(slug, testDateIDStr), http.StatusFound)
	}
}

// RecordTestResultsChange moves a registration on a test date to a different
// test of the course. The registration stays on the same test date; only the
// test it is for changes. The target test is the one the instructor chose or,
// when none is chosen, the participant's next not-yet-passed test. Any
// already-recorded score, pass/fail, attendance or note on the registration is
// left untouched, and no deadline or timing restriction applies.
func RecordTestResultsChange(db *sql.DB) http.HandlerFunc {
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
		registrationID, _ := strconv.ParseInt(r.FormValue("registration_id"), 10, 64)
		testIDStr := strings.TrimSpace(r.FormValue("test_id"))
		var testID int64
		if testIDStr != "" {
			testID, _ = strconv.ParseInt(testIDStr, 10, 64)
		}

		// The registration must exist on this test date in this course.
		var reg models.TestRegistration
		var username string
		err := db.QueryRow(`
			SELECT tr.id, tr.user_id, tr.test_id, tr.test_date_id, u.username
			FROM test_registrations tr
			JOIN test_dates td ON td.id = tr.test_date_id
			JOIN course_runs cr ON cr.id = td.course_run_id
			JOIN users u ON u.id = tr.user_id
			WHERE tr.id = ? AND tr.test_date_id = ? AND cr.course_id = ?`,
			registrationID, testDateID, course.ID).
			Scan(&reg.ID, &reg.UserID, &reg.TestID, &reg.TestDateID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Registration not found."})
			http.Redirect(w, r, recordResultsRedirect(slug, testDateIDStr), http.StatusFound)
			return
		}

		// Resolve the target test: the instructor's choice, or the
		// participant's next not-yet-passed test when none was chosen.
		test, _ := resolveCourseTest(db, course.ID, testID)
		if test == nil && testID != 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid test."})
			http.Redirect(w, r, recordResultsRedirect(slug, testDateIDStr), http.StatusFound)
			return
		}
		if test == nil {
			pc := services.NewProgressCalculator(db, *course)
			next, err := pc.NextNotYetPassedTest(reg.UserID)
			if err != nil {
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
			if next == nil {
				SetFlash(w, FlashMessage{Type: "error", Message: "No next not-yet-passed test for " + username + " — choose a test."})
				http.Redirect(w, r, recordResultsRedirect(slug, testDateIDStr), http.StatusFound)
				return
			}
			test = next
		}

		// A no-op move onto the test it already is for changes nothing.
		if test.ID == reg.TestID {
			SetFlash(w, FlashMessage{Type: "info", Message: fmt.Sprintf("%s is already registered for %s on this date.", username, test.Title)})
			http.Redirect(w, r, recordResultsRedirect(slug, testDateIDStr), http.StatusFound)
			return
		}

		// Refuse moving into a registration that already exists for this
		// participant on this date.
		var count int
		err = db.QueryRow(`
			SELECT COUNT(*) FROM test_registrations
			WHERE user_id = ? AND test_id = ? AND test_date_id = ? AND id != ?`,
			reg.UserID, test.ID, testDateID, reg.ID).Scan(&count)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		if count > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already registered for %s on this date.", username, test.Title)})
			http.Redirect(w, r, recordResultsRedirect(slug, testDateIDStr), http.StatusFound)
			return
		}

		_, err = db.Exec(`UPDATE test_registrations SET test_id = ? WHERE id = ?`, test.ID, reg.ID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not change registration."})
			http.Redirect(w, r, recordResultsRedirect(slug, testDateIDStr), http.StatusFound)
			return
		}
		services.LogActivity(db, user.ID, course.ID, "TEST_REGISTER", "test", test.ID, nil)
		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s's registration to %s.", username, test.Title)})
		http.Redirect(w, r, recordResultsRedirect(slug, testDateIDStr), http.StatusFound)
	}
}
