package handlers

import (
	"database/sql"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"

	"pacer/models"
	"pacer/services"
)

func canManageCourse(user *models.User, cu *models.CourseUser) bool {
	return user.IsStaff || (cu != nil && cu.IsInstructor)
}

// requireInstructor checks that the current user is an instructor for the course
// or a staff user. Returns course and courseUser or writes an error.
func requireInstructor(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil
	}
	if !canManageCourse(user, cu) {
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
			User       models.User
			Pace       string
			GrantedAt  time.Time
			Status     string
			UnitsDone  int
			TotalUnits int
			Failed     int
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

			// Compute RAG status and the count of actual failed test results.
			status, _ := pc.ParticipantStatus(p.User.ID, p.Pace)
			p.Status = status
			tests, _ := pc.ComputeTestsWithStatus(p.User.ID, p.Pace)
			for _, test := range tests {
				if test.Status == services.StatusFailed {
					p.Failed++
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
					strconv.Itoa(p.Failed),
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

// semesterFormat is the required shape for a course run's semester: a
// four-digit year, a hyphen, then SS (summer) or WS (winter).
var semesterFormat = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

// RunListRow is one row of the course-run list. Unset identity attributes are
// left as the empty string / nil so the template can render "Needs review".
type RunListRow struct {
	ID            int64
	Title         string
	Semester      string
	StudyProgram  string
	CourseLevel   string
	Instructor    string
	Status        string
	StatusLabel   string
	TestDateCount int
	EnrolledCount int
}

// ManageCourseRuns shows the sortable, filterable list of a course's runs.
func ManageCourseRuns(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		statusFilter := r.URL.Query().Get("status")
		if statusFilter == "" {
			statusFilter = "all"
		}
		scope := r.URL.Query().Get("scope")
		if scope == "" {
			scope = "all"
		}

		query := `
			SELECT cr.id, cr.title, cr.semester, cr.study_program, cr.course_level,
			       cr.status,
			       (SELECT COUNT(*) FROM test_dates td WHERE td.course_run_id = cr.id),
			       (SELECT COUNT(*) FROM course_run_enrollments cre
			          JOIN users enrolled_user ON enrolled_user.id = cre.user_id
			        WHERE cre.course_run_id = cr.id AND enrolled_user.is_staff = 0
			          AND cr.status <> 'demo'),
			       u.username
			FROM course_runs cr
			LEFT JOIN users u ON u.id = cr.instructor_id
			WHERE cr.course_id = ?`
		args := []any{course.ID}
		if statusFilter == "active" || statusFilter == "completed" || statusFilter == "demo" {
			query += ` AND cr.status = ?`
			args = append(args, statusFilter)
		}
		if scope == "mine" {
			query += ` AND cr.instructor_id = ?`
			args = append(args, user.ID)
		}
		query += ` ORDER BY (cr.semester = '' OR cr.semester IS NULL) ASC,
		           cr.semester DESC, cr.study_program ASC, cr.course_level ASC`

		rows, err := db.Query(query, args...)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var runs []RunListRow
		for rows.Next() {
			var rr RunListRow
			var username sql.NullString
			if err := rows.Scan(&rr.ID, &rr.Title, &rr.Semester, &rr.StudyProgram,
				&rr.CourseLevel, &rr.Status, &rr.TestDateCount, &rr.EnrolledCount, &username); err != nil {
				continue
			}
			if username.Valid {
				rr.Instructor = username.String
			}
			cr := models.CourseRun{Status: rr.Status}
			rr.StatusLabel = cr.StatusLabel()
			runs = append(runs, rr)
		}

		tmpl.Render(w, "courses/manage_course_runs.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"CourseRuns":   runs,
				"StatusFilter": statusFilter,
				"Scope":        scope,
			},
		})
	}
}

// instructorCandidates returns every staff user of the application together
// with every instructor of the course. includeID, if non-nil, is also folded
// in so a run's currently assigned instructor is always among the options.
func instructorCandidates(db *sql.DB, courseID int64, includeID *int64) []models.User {
	query := `
		SELECT id, username FROM users WHERE is_staff = 1
		UNION
		SELECT u.id, u.username FROM users u
		  JOIN course_users cu ON cu.user_id = u.id
		  WHERE cu.course_id = ? AND cu.is_instructor = 1`
	args := []any{courseID}
	if includeID != nil {
		query += ` UNION SELECT id, username FROM users WHERE id = ?`
		args = append(args, *includeID)
	}
	query += ` ORDER BY username`

	rows, err := db.Query(query, args...)
	if err != nil {
		return nil
	}
	defer rows.Close()
	var users []models.User
	for rows.Next() {
		var u models.User
		if err := rows.Scan(&u.ID, &u.Username); err != nil {
			continue
		}
		users = append(users, u)
	}
	return users
}

// renderCourseRunForm renders the create/edit form.
func renderCourseRunForm(w http.ResponseWriter, r *http.Request, db *sql.DB, tmpl TemplateRenderer,
	course *models.Course, cu *models.CourseUser, run models.CourseRun, heading, action string) {
	tmpl.Render(w, "courses/course_run_form.html", PageData{
		User:       MustGetUser(r),
		Course:     course,
		CourseUser: cu,
		Flash:      ConsumeFlash(w, r),
		ActiveTab:  "instructor",
		Data: map[string]any{
			"Run":           &run,
			"Heading":       heading,
			"Action":        action,
			"Instructors":   instructorCandidates(db, course.ID, run.InstructorID),
			"StudyPrograms": []string{"BIF", "BWI"},
			"CourseLevels":  []string{"PRO-1", "PRO-2"},
		},
	})
}

// CourseRunNewForm shows the create-course-run form.
func CourseRunNewForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		run := models.CourseRun{Weeks: 12, TestDateCount: 6, Status: "active", EnrollmentOpen: true}
		action := "/courses/" + slug + "/instructor/courseruns/new/"
		renderCourseRunForm(w, r, db, tmpl, course, cu, run, "Create course run", action)
	}
}

// CourseRunEditForm shows the edit-course-run form for an existing run.
func CourseRunEditForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		action := fmt.Sprintf("/courses/%s/instructor/courseruns/%d/edit/", slug, runID)
		renderCourseRunForm(w, r, db, tmpl, course, cu, *run, "Edit course run", action)
	}
}

// courseRunFormValues collects and validates the form fields shared by create
// and edit. It returns ok=false after setting a flash and the caller should
// redirect back to backURL.
func courseRunFormValues(w http.ResponseWriter, r *http.Request, backURL string) (models.CourseRun, bool) {
	var run models.CourseRun
	run.Title = strings.TrimSpace(r.FormValue("title"))
	run.Semester = strings.TrimSpace(r.FormValue("semester"))
	run.StudyProgram = strings.TrimSpace(r.FormValue("study_program"))
	run.CourseLevel = strings.TrimSpace(r.FormValue("course_level"))
	run.StartDate = strings.TrimSpace(r.FormValue("start_date"))
	run.EndDate = strings.TrimSpace(r.FormValue("end_date"))

	status := r.FormValue("status")
	if status != "completed" && status != "demo" {
		status = "active"
	}
	run.Status = status

	if instr := strings.TrimSpace(r.FormValue("instructor")); instr != "" {
		if id, err := strconv.ParseInt(instr, 10, 64); err == nil {
			run.InstructorID = &id
		}
	}

	weeks, err := strconv.Atoi(strings.TrimSpace(r.FormValue("weeks")))
	if err != nil || weeks < 1 {
		weeks = 12
	}
	run.Weeks = weeks

	tdc, err := strconv.Atoi(strings.TrimSpace(r.FormValue("test_date_count")))
	if err != nil || tdc < 1 {
		tdc = 6
	}
	run.TestDateCount = tdc

	for _, part := range splitComma(r.FormValue("excluded_weeks")) {
		if n, err := strconv.Atoi(part); err == nil {
			run.ExcludedWeeks = append(run.ExcludedWeeks, n)
		}
	}

	// Semester format rule — enforced for every status except Demo, and only
	// when a semester was actually provided (an unset semester is Needs review).
	if run.Status != "demo" && run.Semester != "" && !semesterFormat.MatchString(run.Semester) {
		SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
		http.Redirect(w, r, backURL, http.StatusSeeOther)
		return run, false
	}

	return run, true
}

// CourseRunCreate handles the create-course-run form submission.
func CourseRunCreate(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		backURL := "/courses/" + slug + "/instructor/courseruns/new/"
		run, ok := courseRunFormValues(w, r, backURL)
		if !ok {
			return
		}

		excluded, _ := json.Marshal(run.ExcludedWeeks)
		_, err := db.Exec(`
			INSERT INTO course_runs
			  (course_id, title, start_date, end_date, weeks, excluded_weeks,
			   test_date_count, enrollment_open, semester, study_program,
			   course_level, instructor_id, status)
			VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)`,
			course.ID, run.Title, run.StartDate, run.EndDate, run.Weeks, string(excluded),
			run.TestDateCount, run.Semester, run.StudyProgram, run.CourseLevel,
			run.InstructorID, run.Status)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not create course run."})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusSeeOther)
	}
}

// CourseRunUpdate handles the edit-course-run form submission.
func CourseRunUpdate(db *sql.DB) http.HandlerFunc {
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

		// Ensure the run exists and belongs to this course.
		if _, err := loadCourseRun(db, runID, course.ID); err != nil {
			http.NotFound(w, r)
			return
		}

		backURL := fmt.Sprintf("/courses/%s/instructor/courseruns/%d/edit/", slug, runID)
		run, ok := courseRunFormValues(w, r, backURL)
		if !ok {
			return
		}

		excluded, _ := json.Marshal(run.ExcludedWeeks)
		_, err := db.Exec(`
			UPDATE course_runs SET
			  title = ?, start_date = ?, end_date = ?, weeks = ?, excluded_weeks = ?,
			  test_date_count = ?, semester = ?, study_program = ?, course_level = ?,
			  instructor_id = ?, status = ?
			WHERE id = ? AND course_id = ?`,
			run.Title, run.StartDate, run.EndDate, run.Weeks, string(excluded),
			run.TestDateCount, run.Semester, run.StudyProgram, run.CourseLevel,
			run.InstructorID, run.Status, runID, course.ID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not update course run."})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusSeeOther)
	}
}

// loadCourseRun loads a full course run (including identity attributes) by id.
func loadCourseRun(db *sql.DB, runID, courseID int64) (*models.CourseRun, error) {
	var run models.CourseRun
	var excludedJSON string
	var instructorID sql.NullInt64
	err := db.QueryRow(`
		SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks,
		       test_date_count, enrollment_open, semester, study_program,
		       course_level, instructor_id, status
		FROM course_runs WHERE id = ? AND course_id = ?`, runID, courseID).Scan(
		&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.EndDate, &run.Weeks,
		&excludedJSON, &run.TestDateCount, &run.EnrollmentOpen, &run.Semester,
		&run.StudyProgram, &run.CourseLevel, &instructorID, &run.Status,
	)
	if err != nil {
		return nil, err
	}
	json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
	if instructorID.Valid {
		run.InstructorID = &instructorID.Int64
	}
	return &run, nil
}

type runParticipantRow struct {
	CourseUserID      int64
	User              models.User
	Pace              string
	Status            string
	UnitsDone         int
	TotalUnits        int
	TestsDone         int
	TotalTests        int
	TestFailures      int
	OpenFailures      string
	DaysSinceAttended string
	RegisteredAhead   bool
	NextTestID        int64
	CourseRuns        int
}

type nextTestSummaryRow struct {
	Test         models.Test
	UpNext       int
	SecondOrMore int
}

// loadRunParticipants builds the same progress figures as the former
// course-wide overview, but starts from this run's enrollment roster.
func loadRunParticipants(db *sql.DB, course *models.Course, runID int64) ([]runParticipantRow, error) {
	rows, err := db.Query(`
		SELECT cu.id, u.id, u.email, u.username, u.first_name, u.last_name, cu.pace
		FROM course_run_enrollments cre
		JOIN users u ON u.id = cre.user_id
		JOIN course_users cu ON cu.user_id = u.id AND cu.course_id = ?
		JOIN course_runs current_run ON current_run.id = cre.course_run_id
		WHERE cre.course_run_id = ? AND current_run.status <> 'demo' AND u.is_staff = 0
		ORDER BY u.last_name, u.first_name, u.username`, course.ID, runID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	pc := services.NewProgressCalculator(db, *course)
	var participants []runParticipantRow
	for rows.Next() {
		var p runParticipantRow
		if err := rows.Scan(&p.CourseUserID, &p.User.ID, &p.User.Email, &p.User.Username,
			&p.User.FirstName, &p.User.LastName, &p.Pace); err != nil {
			return nil, err
		}
		units, err := pc.ComputeUnitsWithStatus(p.User.ID, p.Pace)
		if err != nil {
			return nil, err
		}
		p.TotalUnits = len(units)
		if err := db.QueryRow(`
			SELECT COUNT(*) FROM course_run_enrollments other_enrollment
			JOIN course_runs other_run ON other_run.id = other_enrollment.course_run_id
			WHERE other_enrollment.user_id = ? AND other_run.course_id = ?
			  AND other_run.status <> 'demo'`, p.User.ID, course.ID).Scan(&p.CourseRuns); err != nil {
			return nil, err
		}
		for _, unit := range units {
			if unit.Status == services.StatusCompleted || unit.Status == services.StatusCompletedLate {
				p.UnitsDone++
			}
		}

		// These test figures deliberately use every sitting in every run of this
		// course. A later pass does not erase an earlier failed sitting.
		if err := db.QueryRow(`
			SELECT COUNT(*) FROM test_results tr
			JOIN test_registrations reg ON reg.id = tr.test_registration_id
			JOIN tests t ON t.id = reg.test_id
			WHERE reg.user_id = ? AND t.course_id = ?
			  AND tr.attended = 1 AND tr.passed = 0`,
			p.User.ID, course.ID).Scan(&p.TestFailures); err != nil {
			return nil, err
		}
		if err := db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id = ?`, course.ID).Scan(&p.TotalTests); err != nil {
			return nil, err
		}
		if err := db.QueryRow(`
			SELECT COUNT(DISTINCT t.id) FROM tests t
			JOIN test_registrations reg ON reg.test_id = t.id AND reg.user_id = ?
			JOIN test_results tr ON tr.test_registration_id = reg.id
			WHERE t.course_id = ? AND tr.passed = 1`,
			p.User.ID, course.ID).Scan(&p.TestsDone); err != nil {
			return nil, err
		}

		p.OpenFailures = "—"
		err = db.QueryRow(`
			SELECT t.id FROM tests t
			WHERE t.course_id = ? AND NOT EXISTS (
				SELECT 1 FROM test_registrations reg
				JOIN test_results tr ON tr.test_registration_id = reg.id
				WHERE reg.user_id = ? AND reg.test_id = t.id AND tr.passed = 1
			)
			ORDER BY t.running_number LIMIT 1`, course.ID, p.User.ID).Scan(&p.NextTestID)
		if err != nil && err != sql.ErrNoRows {
			return nil, err
		}
		if err == nil {
			var openFailures int
			if err := db.QueryRow(`
				SELECT COUNT(*) FROM test_results tr
				JOIN test_registrations reg ON reg.id = tr.test_registration_id
				WHERE reg.user_id = ? AND reg.test_id = ?
				  AND tr.attended = 1 AND tr.passed = 0`,
				p.User.ID, p.NextTestID).Scan(&openFailures); err != nil {
				return nil, err
			}
			p.OpenFailures = strconv.Itoa(openFailures)
		}

		p.DaysSinceAttended = "—"
		var lastAttended time.Time
		err = db.QueryRow(`
			SELECT td.scheduled_at FROM test_results tr
			JOIN test_registrations reg ON reg.id = tr.test_registration_id
			JOIN tests t ON t.id = reg.test_id
			JOIN test_dates td ON td.id = reg.test_date_id
			WHERE reg.user_id = ? AND t.course_id = ? AND tr.attended = 1
			ORDER BY td.scheduled_at DESC LIMIT 1`, p.User.ID, course.ID).Scan(&lastAttended)
		if err != nil && err != sql.ErrNoRows {
			return nil, err
		}
		if err == nil {
			days := int(time.Since(lastAttended).Hours() / 24)
			if days < 0 {
				days = 0
			}
			p.DaysSinceAttended = strconv.Itoa(days)
		}
		if err := db.QueryRow(`
			SELECT EXISTS (
				SELECT 1 FROM test_registrations reg
				JOIN tests t ON t.id = reg.test_id
				JOIN test_dates td ON td.id = reg.test_date_id
				WHERE reg.user_id = ? AND t.course_id = ? AND td.scheduled_at > ?
			)`, p.User.ID, course.ID, time.Now()).Scan(&p.RegisteredAhead); err != nil {
			return nil, err
		}
		p.Status, _ = pc.ParticipantStatus(p.User.ID, p.Pace)
		participants = append(participants, p)
	}
	return participants, rows.Err()
}

// CourseRunOverview shows progress for exactly one run's roster.
func CourseRunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		var instructor sql.NullString
		db.QueryRow(`SELECT username FROM users WHERE id = ?`, run.InstructorID).Scan(&instructor)
		participants, err := loadRunParticipants(db, course, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="course_run_%d.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Name", "Course runs", "Email", "Units completed", "Total units", "Tests completed", "Total tests", "Test failures", "Open failures", "Days since last attended", "Registered ahead", "Status"})
			for _, p := range participants {
				registeredAhead := ""
				if p.RegisteredAhead {
					registeredAhead = "yes"
				}
				cw.Write([]string{p.User.FullName(), strconv.Itoa(p.CourseRuns), p.User.Email, strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TotalUnits), strconv.Itoa(p.TestsDone), strconv.Itoa(p.TotalTests), strconv.Itoa(p.TestFailures), p.OpenFailures, p.DaysSinceAttended, registeredAhead, statusText(p.Status)})
			}
			cw.Flush()
			return
		}

		testRows, err := db.Query(`
			SELECT id, course_id, running_number, title, description, after_unit_id
			FROM tests WHERE course_id = ? ORDER BY running_number`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var summary []nextTestSummaryRow
		for testRows.Next() {
			var row nextTestSummaryRow
			if err := testRows.Scan(&row.Test.ID, &row.Test.CourseID, &row.Test.RunningNumber,
				&row.Test.Title, &row.Test.Description, &row.Test.AfterUnitID); err != nil {
				testRows.Close()
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
			for _, participant := range participants {
				if participant.NextTestID == row.Test.ID {
					row.UpNext++
					if participant.OpenFailures != "0" {
						row.SecondOrMore++
					}
				}
			}
			summary = append(summary, row)
		}
		if err := testRows.Close(); err != nil || testRows.Err() != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		tmpl.Render(w, "courses/course_run_overview.html", PageData{User: user, Course: course, CourseUser: cu, Flash: ConsumeFlash(w, r), ActiveTab: "instructor", Data: map[string]any{
			"Run": run, "Instructor": instructor.String, "Participants": participants, "NextTestSummary": summary,
		}})
	}
}

func statusText(status string) string {
	switch status {
	case services.ParticipantYellow:
		return "Behind"
	case services.ParticipantRed:
		return "At risk"
	default:
		return "On track"
	}
}

// CourseRunEnrollments manages membership of one run.
func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if !user.IsStaff && (cu == nil || (!cu.IsParticipant && !cu.IsInstructor)) {
			http.Error(w, "forbidden", http.StatusForbidden)
			return
		}
		canManage := canManageCourse(user, cu)
		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		type candidate struct {
			CourseUserID int64
			User         models.User
		}
		type enrollmentParticipant struct {
			CourseUserID int64
			User         models.User
			MoveRuns     []models.CourseRun
		}
		rows, err := db.Query(`SELECT cu.id, u.id, u.username, u.email FROM course_users cu JOIN users u ON u.id=cu.user_id WHERE cu.course_id=? AND cu.is_participant=1 AND NOT EXISTS (SELECT 1 FROM course_run_enrollments cre WHERE cre.course_run_id=? AND cre.user_id=u.id) ORDER BY u.username`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", 500)
			return
		}
		var candidates []candidate
		for rows.Next() {
			var c candidate
			if rows.Scan(&c.CourseUserID, &c.User.ID, &c.User.Username, &c.User.Email) == nil {
				candidates = append(candidates, c)
			}
		}
		rows.Close()

		rows, err = db.Query(`
			SELECT cu.id, u.id, u.username, u.email
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			JOIN course_users cu ON cu.user_id = u.id AND cu.course_id = ?
			WHERE cre.course_run_id = ? ORDER BY u.username`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", 500)
			return
		}
		var participants []enrollmentParticipant
		for rows.Next() {
			var p enrollmentParticipant
			if rows.Scan(&p.CourseUserID, &p.User.ID, &p.User.Username, &p.User.Email) != nil {
				continue
			}
			moveRows, queryErr := db.Query(`
				SELECT cr.id, cr.title FROM course_runs cr
				WHERE cr.course_id = ? AND cr.id <> ?
				  AND NOT EXISTS (SELECT 1 FROM course_run_enrollments held WHERE held.course_run_id = cr.id AND held.user_id = ?)
				ORDER BY cr.start_date, cr.title`, course.ID, runID, p.User.ID)
			if queryErr != nil {
				rows.Close()
				http.Error(w, "db error", 500)
				return
			}
			for moveRows.Next() {
				var destination models.CourseRun
				if moveRows.Scan(&destination.ID, &destination.Title) == nil {
					p.MoveRuns = append(p.MoveRuns, destination)
				}
			}
			moveRows.Close()
			participants = append(participants, p)
		}
		rows.Close()
		tmpl.Render(w, "courses/course_run_enrollments.html", PageData{User: user, Course: course, CourseUser: cu, Flash: ConsumeFlash(w, r), ActiveTab: "instructor", Data: map[string]any{"Run": run, "Participants": participants, "Candidates": candidates, "CanManage": canManage}})
	}
}

func CourseRunEnroll(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		user := MustGetUser(r)
		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if !canManageCourse(user, cu) {
			SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusSeeOther)
			return
		}
		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		r.ParseForm()
		cuID, _ := strconv.ParseInt(r.FormValue("course_user_id"), 10, 64)
		var userID int64
		var username string
		err = db.QueryRow(`SELECT cu.user_id,u.username FROM course_users cu JOIN users u ON u.id=cu.user_id WHERE cu.id=? AND cu.course_id=? AND cu.is_participant=1`, cuID, course.ID).Scan(&userID, &username)
		if err == nil {
			_, err = db.Exec(`INSERT INTO course_run_enrollments(user_id,course_run_id) VALUES(?,?) ON CONFLICT(user_id,course_run_id) DO NOTHING`, userID, runID)
		}
		if err != nil {
			http.Error(w, "db error", 500)
			return
		}
		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, run.Title)})
		http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusSeeOther)
	}
}

// CourseRunMoveEnrollment moves only the enrollment; registrations and their
// results stay attached to the original test dates as study history.
func CourseRunMoveEnrollment(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		cuID, _ := strconv.ParseInt(r.PathValue("courseUserID"), 10, 64)
		user := MustGetUser(r)
		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if !canManageCourse(user, cu) {
			SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusSeeOther)
			return
		}
		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		targetRunID, _ := strconv.ParseInt(r.FormValue("target_run_id"), 10, 64)
		var userID int64
		var username, targetTitle string
		err = db.QueryRow(`SELECT cu.user_id, u.username FROM course_users cu JOIN users u ON u.id=cu.user_id WHERE cu.id=? AND cu.course_id=?`, cuID, course.ID).Scan(&userID, &username)
		if err == nil {
			err = db.QueryRow(`SELECT title FROM course_runs WHERE id=? AND course_id=? AND id<>?`, targetRunID, course.ID, runID).Scan(&targetTitle)
		}
		if err != nil {
			http.NotFound(w, r)
			return
		}
		result, err := db.Exec(`UPDATE course_run_enrollments SET course_run_id=? WHERE user_id=? AND course_run_id=? AND NOT EXISTS (SELECT 1 FROM course_run_enrollments WHERE user_id=? AND course_run_id=?)`, targetRunID, userID, runID, userID, targetRunID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		changed, _ := result.RowsAffected()
		if changed != 1 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not move participant to that run."})
		} else {
			SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s to %s.", username, targetTitle)})
		}
		http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusSeeOther)
	}
}

func CourseRunRemoveEnrollment(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		cuID, _ := strconv.ParseInt(r.PathValue("courseUserID"), 10, 64)
		user := MustGetUser(r)
		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if !canManageCourse(user, cu) {
			SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusSeeOther)
			return
		}
		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		var userID int64
		var username string
		err = db.QueryRow(`SELECT cu.user_id,u.username FROM course_users cu JOIN users u ON u.id=cu.user_id WHERE cu.id=? AND cu.course_id=?`, cuID, course.ID).Scan(&userID, &username)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		_, err = db.Exec(`DELETE FROM course_run_enrollments WHERE user_id=? AND course_run_id=?`, userID, runID)
		if err != nil {
			http.Error(w, "db error", 500)
			return
		}
		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, run.Title)})
		http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, runID), http.StatusSeeOther)
	}
}

// CourseRunTestDates shows a run's test dates, offering recording results,
// exporting registrations and generating new test dates.
func CourseRunTestDates(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		type TestDateItem struct {
			TestDate          models.TestDate
			RegistrationCount int
		}
		tdRows, _ := db.Query(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, runID)
		var testDates []TestDateItem
		if tdRows != nil {
			for tdRows.Next() {
				var td TestDateItem
				tdRows.Scan(&td.TestDate.ID, &td.TestDate.CourseRunID, &td.TestDate.ScheduledAt, &td.TestDate.RegistrationDeadline)
				db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ?`, td.TestDate.ID).Scan(&td.RegistrationCount)
				testDates = append(testDates, td)
			}
			tdRows.Close()
		}

		tmpl.Render(w, "courses/testdates.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":       run,
				"TestDates": testDates,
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
			Reg        models.TestRegistration
			User       models.User
			Test       models.Test
			Result     *models.TestResult
			NextTestID int64
		}
		type ParticipantOption struct {
			User       models.User
			NextTestID int64
		}

		rows, err := db.Query(`
			SELECT tr.id, tr.user_id, tr.test_id, tr.test_date_id,
			       u.email, u.username, u.first_name, u.last_name,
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
				&row.User.Email, &row.User.Username, &row.User.FirstName, &row.User.LastName,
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
			row.NextTestID = nextNotPassedTestID(db, course.ID, row.Reg.UserID)
			registrations = append(registrations, row)
		}

		var tests []models.Test
		testRows, err := db.Query(`SELECT id, course_id, running_number, title FROM tests WHERE course_id = ? ORDER BY running_number`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		for testRows.Next() {
			var test models.Test
			if testRows.Scan(&test.ID, &test.CourseID, &test.RunningNumber, &test.Title) == nil {
				tests = append(tests, test)
			}
		}
		testRows.Close()

		var participants []ParticipantOption
		participantRows, err := db.Query(`
			SELECT u.id, u.username, u.email
			FROM course_users cu JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.is_participant = 1
			ORDER BY u.username`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		for participantRows.Next() {
			var participant ParticipantOption
			if participantRows.Scan(&participant.User.ID, &participant.User.Username, &participant.User.Email) == nil {
				participant.NextTestID = nextNotPassedTestID(db, course.ID, participant.User.ID)
				participants = append(participants, participant)
			}
		}
		participantRows.Close()

		tmpl.Render(w, "courses/record_test_results.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"TestDate":      td,
				"Registrations": registrations,
				"Tests":         tests,
				"Participants":  participants,
			},
		})
	}
}

// nextNotPassedTestID returns the first test for which the participant has no
// attended passing result. Registrations and ungraded or failed results do not
// make a test count as passed.
func nextNotPassedTestID(db *sql.DB, courseID, userID int64) int64 {
	var testID int64
	_ = db.QueryRow(`
		SELECT t.id FROM tests t
		WHERE t.course_id = ? AND NOT EXISTS (
			SELECT 1 FROM test_registrations tr
			JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.user_id = ? AND tr.test_id = t.id
			  AND res.attended = 1 AND res.passed = 1
		)
		ORDER BY t.running_number LIMIT 1`, courseID, userID).Scan(&testID)
	return testID
}

func resultPageURL(slug, testDateID string) string {
	return "/courses/" + slug + "/instructor/test-dates/" + testDateID + "/results/"
}

// AddTestDateParticipant creates an instructor correction registration without
// creating a result or applying participant self-service deadline rules.
func AddTestDateParticipant(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug, testDateIDStr := r.PathValue("slug"), r.PathValue("id")
		testDateID, _ := strconv.ParseInt(testDateIDStr, 10, 64)
		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		userID, _ := strconv.ParseInt(r.FormValue("participant_id"), 10, 64)
		testID, _ := strconv.ParseInt(r.FormValue("test_id"), 10, 64)
		var username string
		err := db.QueryRow(`
			SELECT u.username FROM course_users cu JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.user_id = ? AND cu.is_participant = 1`, course.ID, userID).Scan(&username)
		if err == nil && testID == 0 {
			testID = nextNotPassedTestID(db, course.ID, userID)
		}
		var testTitle string
		if err == nil {
			err = db.QueryRow(`SELECT title FROM tests WHERE id = ? AND course_id = ?`, testID, course.ID).Scan(&testTitle)
		}
		var dateExists int
		if err == nil {
			err = db.QueryRow(`SELECT 1 FROM test_dates td JOIN course_runs cr ON cr.id = td.course_run_id WHERE td.id = ? AND cr.course_id = ?`, testDateID, course.ID).Scan(&dateExists)
		}
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Choose a participant and test."})
			http.Redirect(w, r, resultPageURL(slug, testDateIDStr), http.StatusSeeOther)
			return
		}
		var duplicate int
		if db.QueryRow(`SELECT 1 FROM test_registrations WHERE user_id = ? AND test_id = ? AND test_date_id = ?`, userID, testID, testDateID).Scan(&duplicate) == nil {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already registered for %s on this date.", username, testTitle)})
			http.Redirect(w, r, resultPageURL(slug, testDateIDStr), http.StatusSeeOther)
			return
		}
		if _, err := db.Exec(`INSERT INTO test_registrations (user_id, test_id, test_date_id) VALUES (?, ?, ?)`, userID, testID, testDateID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("Could not register %s for %s.", username, testTitle)})
		} else {
			SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Registered %s for %s.", username, testTitle)})
		}
		http.Redirect(w, r, resultPageURL(slug, testDateIDStr), http.StatusSeeOther)
	}
}

// ChangeTestRegistrationTest re-points one registration while preserving its
// date and any attached result exactly as recorded.
func ChangeTestRegistrationTest(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug, testDateIDStr := r.PathValue("slug"), r.PathValue("id")
		testDateID, _ := strconv.ParseInt(testDateIDStr, 10, 64)
		registrationID, _ := strconv.ParseInt(r.PathValue("registrationID"), 10, 64)
		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		var userID int64
		var username string
		err := db.QueryRow(`
			SELECT tr.user_id, u.username FROM test_registrations tr
			JOIN users u ON u.id = tr.user_id
			JOIN test_dates td ON td.id = tr.test_date_id
			JOIN course_runs cr ON cr.id = td.course_run_id
			WHERE tr.id = ? AND tr.test_date_id = ? AND cr.course_id = ?`, registrationID, testDateID, course.ID).Scan(&userID, &username)
		testID, _ := strconv.ParseInt(r.FormValue("test_id"), 10, 64)
		if err == nil && testID == 0 {
			testID = nextNotPassedTestID(db, course.ID, userID)
		}
		var testTitle string
		if err == nil {
			err = db.QueryRow(`SELECT title FROM tests WHERE id = ? AND course_id = ?`, testID, course.ID).Scan(&testTitle)
		}
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Choose a test."})
			http.Redirect(w, r, resultPageURL(slug, testDateIDStr), http.StatusSeeOther)
			return
		}
		var duplicate int
		if db.QueryRow(`SELECT 1 FROM test_registrations WHERE user_id = ? AND test_id = ? AND test_date_id = ? AND id <> ?`, userID, testID, testDateID, registrationID).Scan(&duplicate) == nil {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already registered for %s on this date.", username, testTitle)})
			http.Redirect(w, r, resultPageURL(slug, testDateIDStr), http.StatusSeeOther)
			return
		}
		if _, err := db.Exec(`UPDATE test_registrations SET test_id = ? WHERE id = ?`, testID, registrationID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not change the registration's test."})
		} else {
			SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s's registration to %s.", username, testTitle)})
		}
		http.Redirect(w, r, resultPageURL(slug, testDateIDStr), http.StatusSeeOther)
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

		// Parse form: reg_ID_attended, reg_ID_percentage, reg_ID_passed, reg_ID_notes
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

		// Validate all percentages before writing anything, so an invalid
		// entry leaves every stored score unchanged.
		percentages := make(map[int64]*float64, len(regIDs))
		for _, regID := range regIDs {
			key := strconv.FormatInt(regID, 10)
			pctStr := strings.TrimSpace(r.FormValue("percentage_" + key))
			if pctStr == "" {
				continue
			}
			pct, err := strconv.ParseFloat(pctStr, 64)
			if err != nil {
				SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%q is not a valid percentage. Enter a number between 0 and 100. Nothing was saved.", pctStr)})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
				return
			}
			if pct < 0 || pct > 100 {
				SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("Invalid score: %s is not between 0 and 100. Scores must be a percentage between 0 and 100. Nothing was saved.", pctStr)})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
				return
			}
			v := pct
			percentages[regID] = &v
		}

		for _, regID := range regIDs {
			key := strconv.FormatInt(regID, 10)
			attended := r.FormValue("attended_"+key) == "1"
			passedStr := r.FormValue("passed_" + key)
			notes := r.FormValue("notes_" + key)

			percentage := percentages[regID]
			var passed *bool
			if passedStr == "1" {
				t := true
				passed = &t
			} else if passedStr == "0" {
				f := false
				passed = &f
			}

			_, err = db.Exec(`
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
