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

// enrollmentDenied is the message shown to a participant who reaches an
// enrollment surface but may not change it — both on arrival and on any attempt.
const enrollmentDenied = "Only instructors can change enrollments."

// canManageEnrollments reports whether the user may create or edit a course run
// and enroll, move or remove a participant: any instructor of the course, or a
// staff user.
func canManageEnrollments(user *models.User, cu *models.CourseUser) bool {
	if user != nil && user.IsStaff {
		return true
	}
	return cu != nil && cu.IsInstructor
}

// requireInstructor checks that the current user may manage the course (an
// instructor of the course, or a staff user).
// Returns course and courseUser or writes error and returns nil, nil.
func requireInstructor(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil
	}
	if !canManageEnrollments(user, cu) {
		http.Error(w, "forbidden", http.StatusForbidden)
		return nil, nil
	}
	return course, cu
}

// loadEnrollmentContext loads the course, the current user's course role and the
// run for an enrollment surface. Unlike requireInstructor it lets any member of
// the course (or a staff user) through, so a participant can see the page even
// though they may not change it. ok is false (after writing 404) when the course
// or run does not exist, or the user has no relationship to the course at all.
// canManage reports whether the user may actually change enrollments.
func loadEnrollmentContext(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string, runID int64) (course *models.Course, cu *models.CourseUser, run *models.CourseRun, canManage, ok bool) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil, nil, false, false
	}
	if cu == nil && !user.IsStaff {
		// No relationship to this course — not even a viewer.
		http.NotFound(w, r)
		return nil, nil, nil, false, false
	}
	run, err = loadCourseRun(db, runID, course.ID)
	if err != nil {
		http.NotFound(w, r)
		return nil, nil, nil, false, false
	}
	return course, cu, run, canManageEnrollments(user, cu), true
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
			          JOIN users eu ON eu.id = cre.user_id
			          WHERE cre.course_run_id = cr.id AND eu.is_staff = 0),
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

// participantStatusBadge maps a RAG participant status to its exact overview
// label and CSS class.
func participantStatusBadge(status string) (label, class string) {
	switch status {
	case services.ParticipantRed:
		return "At risk", "status-red"
	case services.ParticipantYellow:
		return "Behind", "status-yellow"
	default:
		return "On track", "status-green"
	}
}

// runInstructorName returns the assigned instructor's username, or "Needs
// review" when the run has no instructor set.
func runInstructorName(db *sql.DB, run *models.CourseRun) string {
	if run.InstructorID == nil {
		return "Needs review"
	}
	var username string
	if err := db.QueryRow(`SELECT username FROM users WHERE id = ?`, *run.InstructorID).Scan(&username); err != nil {
		return "Needs review"
	}
	return username
}

// runOverviewParticipant is one row of a run's overview participant table.
type runOverviewParticipant struct {
	User                models.User
	RunCount            int
	UnitsDone           int
	TotalUnits          int
	TestsDone           int
	TotalTests          int
	TestFailures        int            // Total failed sittings across all course tests and runs
	OpenFailures        *int           // Failed sittings of next test; nil when no next test
	DaysSinceLastAttended *int         // Days since most recent attended test; nil when never attended
	HasFutureRegistration bool         // Has any registration for an upcoming test date
	NextTestID          *int64         // ID of the participant's next test (lowest with no passing result)
	StatusLabel         string
	StatusClass         string
}

// runOverviewSummary holds next-test summary data for a single course test.
type runOverviewSummary struct {
	TestNumber  int
	TestTitle   string
	UpNext      int // How many of this run's participants have this test as their next test
	SecondTry   int // Of those, how many have at least one failed sitting of it
}

// CourseRunOverview shows the participants enrolled in one run with their
// per-participant progress figures, scoped to that run's roster.
func CourseRunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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

		// Load course tests ordered by running number (for next-test summary)
		courseTestsRows, err := db.Query(`
			SELECT id, running_number, title FROM tests WHERE course_id = ? ORDER BY running_number ASC`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		type courseTestInfo struct {
			ID           int64
			RunningNumber int
			Title        string
		}
		var courseTests []courseTestInfo
		if courseTestsRows != nil {
			for courseTestsRows.Next() {
				var ct courseTestInfo
				courseTestsRows.Scan(&ct.ID, &ct.RunningNumber, &ct.Title)
				courseTests = append(courseTests, ct)
			}
			courseTestsRows.Close()
		}

		// Staff-role users never contribute to progression figures, so they are
		// excluded from the overview entirely (Requirement 6).
		rows, err := db.Query(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name,
			       COALESCE(cu2.pace, 'normal')
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			LEFT JOIN course_users cu2 ON cu2.user_id = u.id AND cu2.course_id = ?
			WHERE cre.course_run_id = ? AND u.is_staff = 0
			ORDER BY u.last_name, u.first_name, u.username`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		berlin, _ := time.LoadLocation("Europe/Berlin")
		now := time.Now().In(berlin)
		var participants []runOverviewParticipant
		// Track which test each participant has as their next test (for summary)
		nextTestCounts := make(map[int64]int)  // testID -> count of participants with this as next test
		for rows.Next() {
			var p runOverviewParticipant
			var pace string
			if err := rows.Scan(&p.User.ID, &p.User.Email, &p.User.Username,
				&p.User.FirstName, &p.User.LastName, &pace); err != nil {
				continue
			}

			// Course runs count: the number of runs this participant is enrolled
			// in, excluding Demo-run enrollments so they never contribute to a real
			// run's figures (Requirements 5 and 6). It is a per-participant figure,
			// so it reads the same regardless of which run's overview is open.
			db.QueryRow(`
				SELECT COUNT(*) FROM course_run_enrollments cre
				JOIN course_runs cr ON cr.id = cre.course_run_id
				WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'demo'`,
				p.User.ID, course.ID).Scan(&p.RunCount)

			pc := services.NewProgressCalculator(db, *course)
			units, _ := pc.ComputeUnitsWithStatus(p.User.ID, pace)
			p.TotalUnits = len(units)
			for _, u := range units {
				if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
					p.UnitsDone++
				}
			}

			tests, _ := pc.ComputeTestsWithStatus(p.User.ID, pace)
			p.TotalTests = len(tests)
			for _, t := range tests {
				passed := t.Status == services.StatusPassedOnTime || t.Status == services.StatusPassedLate
				if passed {
					p.TestsDone++
				}
			}

			// Total test failures: count all attended+failed results for this user
			// across ALL tests and ALL registrations in the course.
			db.QueryRow(`
				SELECT COUNT(*) FROM test_registrations tr
				JOIN tests t ON t.id = tr.test_id
				JOIN test_results res ON res.test_registration_id = tr.id
				WHERE tr.user_id = ? AND t.course_id = ?
				  AND res.attended = 1 AND res.passed = 0`,
				p.User.ID, course.ID).Scan(&p.TestFailures)

			// Determine next test ID: the lowest running_number test with no passing result.
			// A passing result means ANY registration where attended=1 and passed=1.
			nextTestRows, err := db.Query(`
				SELECT t.id FROM tests t
				WHERE t.course_id = ?
				  AND NOT EXISTS (
					SELECT 1 FROM test_registrations tr
					JOIN test_results res ON res.test_registration_id = tr.id
					WHERE tr.user_id = ? AND tr.test_id = t.id
					  AND res.attended = 1 AND res.passed = 1
				)
				ORDER BY t.running_number ASC
				LIMIT 1`, course.ID, p.User.ID)
			if err == nil && nextTestRows.Next() {
				var nextTestID int64
				nextTestRows.Scan(&nextTestID)
				p.NextTestID = &nextTestID
			}
			if nextTestRows != nil {
				nextTestRows.Close()
			}

			// Open failures: failed sittings of the next test specifically.
			if p.NextTestID != nil {
				var openFailures int
				db.QueryRow(`
					SELECT COUNT(*) FROM test_registrations tr
					JOIN test_results res ON res.test_registration_id = tr.id
					WHERE tr.user_id = ? AND tr.test_id = ?
					  AND res.attended = 1 AND res.passed = 0`,
					p.User.ID, *p.NextTestID).Scan(&openFailures)
				p.OpenFailures = &openFailures
			}
			// If no next test (passed everything), OpenFailures stays nil → shows placeholder.

			// Days since last attended: most recent test_date where they had an attended result.
			var lastAttendedSQL sql.NullString
			err = db.QueryRow(`
				SELECT MAX(td.scheduled_at) FROM test_registrations tr
				JOIN tests t ON t.id = tr.test_id
				JOIN test_dates td ON td.id = tr.test_date_id
				JOIN test_results res ON res.test_registration_id = tr.id
				WHERE tr.user_id = ? AND t.course_id = ? AND res.attended = 1`,
				p.User.ID, course.ID).Scan(&lastAttendedSQL)
			if err == nil && lastAttendedSQL.Valid {
				// Parse the datetime string - modernc.org/sqlite returns strings
				attendedTime, parseErr := time.Parse("2006-01-02T15:04:05.999999999-07:00", lastAttendedSQL.String)
				if parseErr != nil {
					// Fallback to a simpler format
					attendedTime, parseErr = time.Parse("2006-01-02T15:04:05-07:00", lastAttendedSQL.String)
				}
				if parseErr == nil {
					var daysSince int
					daysSince = int(now.Sub(attendedTime.In(berlin)).Hours() / 24)
					p.DaysSinceLastAttended = &daysSince
				}
			}
			// If never attended, DaysSinceLastAttended stays nil → shows placeholder.

			// Registered ahead: any registration for a test_date in the future.
			var futureCount int
			db.QueryRow(`
				SELECT COUNT(*) FROM test_registrations tr
				JOIN test_dates td ON td.id = tr.test_date_id
				WHERE tr.user_id = ? AND td.scheduled_at > datetime('now')`,
				p.User.ID).Scan(&futureCount)
			p.HasFutureRegistration = futureCount > 0

			// Track next test for summary
			if p.NextTestID != nil {
				nextTestCounts[*p.NextTestID]++
			}

			status, _ := pc.ParticipantStatus(p.User.ID, pace)
			p.StatusLabel, p.StatusClass = participantStatusBadge(status)

			participants = append(participants, p)
		}

		// Build next-test summary: one row per course test.
		var summary []runOverviewSummary
		for _, ct := range courseTests {
			upNext := 0
			secondTry := 0
			if count, ok := nextTestCounts[ct.ID]; ok {
				upNext = count
				// Now compute how many of those have at least one failed sitting of this test.
				// We need to iterate through participants with this next test and check their failures.
				for _, p := range participants {
					if p.NextTestID != nil && *p.NextTestID == ct.ID {
						// Check if they have any failed sitting of this test
						var failCount int
						db.QueryRow(`
							SELECT COUNT(*) FROM test_registrations tr
							JOIN test_results res ON res.test_registration_id = tr.id
							WHERE tr.user_id = ? AND tr.test_id = ?
							  AND res.attended = 1 AND res.passed = 0`,
							p.User.ID, ct.ID).Scan(&failCount)
						if failCount > 0 {
							secondTry++
						}
					}
				}
			}
			summary = append(summary, runOverviewSummary{
				TestNumber:  ct.RunningNumber,
				TestTitle:   ct.Title,
				UpNext:      upNext,
				SecondTry:   secondTry,
			})
		}

		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="run_%d_participants.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Username", "Email", "Units Done", "Total Units", "Tests Done", "Total Tests", "Test Failures", "Open Failures", "Days Since Last Attended", "Registered Ahead", "Status"})
			for _, p := range participants {
				openFailStr := "—"
				if p.OpenFailures != nil {
					openFailStr = strconv.Itoa(*p.OpenFailures)
				}
				daysStr := "—"
				if p.DaysSinceLastAttended != nil {
					daysStr = strconv.Itoa(*p.DaysSinceLastAttended)
				}
				hasFuture := ""
				if p.HasFutureRegistration {
					hasFuture = "✓"
				}
				cw.Write([]string{
					p.User.Username, p.User.Email,
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.TestsDone), strconv.Itoa(p.TotalTests),
					strconv.Itoa(p.TestFailures), openFailStr, daysStr, hasFuture, p.StatusLabel,
				})
			}
			cw.Flush()
			return
		}

		statusLabel := run.StatusLabel()
		tmpl.Render(w, "courses/course_run_overview.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":            run,
				"InstructorName": runInstructorName(db, run),
				"StatusLabel":    statusLabel,
				"StatusClass":    "status-" + run.Status,
				"Participants":   participants,
				"Summary":        summary,
			},
		})
	}
}

// CourseRunEnrollments lists a run's enrolled participants and offers
// enroll/remove controls.
func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu, run, canManage, ok := loadEnrollmentContext(w, r, db, slug, runID)
		if !ok {
			return
		}

		type moveTarget struct {
			RunID int64
			Title string
		}
		type enrolledRow struct {
			UserID      int64
			Username    string
			Email       string
			MoveTargets []moveTarget
		}
		var enrolled []enrolledRow
		eRows, err := db.Query(`
			SELECT u.id, u.username, u.email
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.course_run_id = ?
			ORDER BY u.username`, runID)
		if err == nil {
			for eRows.Next() {
				var row enrolledRow
				eRows.Scan(&row.UserID, &row.Username, &row.Email)
				enrolled = append(enrolled, row)
			}
			eRows.Close()
		}

		// For each enrolled participant, the runs they may be moved to are this
		// course's other runs they are not already enrolled in — which excludes
		// the run they are being moved from (Requirement 4).
		for i := range enrolled {
			tRows, err := db.Query(`
				SELECT cr.id, cr.title
				FROM course_runs cr
				WHERE cr.course_id = ?
				  AND cr.id NOT IN (SELECT course_run_id FROM course_run_enrollments WHERE user_id = ?)
				ORDER BY cr.title`, course.ID, enrolled[i].UserID)
			if err == nil {
				for tRows.Next() {
					var t moveTarget
					tRows.Scan(&t.RunID, &t.Title)
					enrolled[i].MoveTargets = append(enrolled[i].MoveTargets, t)
				}
				tRows.Close()
			}
		}

		type candidateRow struct {
			CourseUserID int64
			Username     string
			Email        string
		}
		var candidates []candidateRow
		cRows, err := db.Query(`
			SELECT cu2.id, u.username, u.email
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.course_id = ? AND cu2.is_participant = 1
			  AND u.id NOT IN (SELECT user_id FROM course_run_enrollments WHERE course_run_id = ?)
			ORDER BY u.username`, course.ID, runID)
		if err == nil {
			for cRows.Next() {
				var row candidateRow
				cRows.Scan(&row.CourseUserID, &row.Username, &row.Email)
				candidates = append(candidates, row)
			}
			cRows.Close()
		}

		tmpl.Render(w, "courses/course_run_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":        run,
				"Enrolled":   enrolled,
				"Candidates": candidates,
				"CanManage":  canManage,
			},
		})
	}
}

// CourseRunEnroll enrolls a course participant into a run.
func CourseRunEnroll(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)

		course, _, run, canManage, ok := loadEnrollmentContext(w, r, db, slug, runID)
		if !ok {
			return
		}

		backURL := fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments", slug, runID)

		if !canManage {
			SetFlash(w, FlashMessage{Type: "error", Message: enrollmentDenied})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		courseUserID, _ := strconv.ParseInt(r.FormValue("course_user_id"), 10, 64)

		var targetUserID int64
		var username string
		err := db.QueryRow(`
			SELECT u.id, u.username FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.id = ? AND cu2.course_id = ? AND cu2.is_participant = 1`,
			courseUserID, course.ID).Scan(&targetUserID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}

		var seq int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id IN (SELECT id FROM course_runs WHERE course_id = ?)`,
			targetUserID, course.ID).Scan(&seq)

		_, err = db.Exec(`
			INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id, sequence)
			VALUES (?, ?, ?)`, targetUserID, runID, seq+1)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll participant."})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, run.Title)})
		http.Redirect(w, r, backURL, http.StatusSeeOther)
	}
}

// CourseRunUnenroll removes a participant from a run.
func CourseRunUnenroll(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		targetUserID, _ := strconv.ParseInt(r.PathValue("userID"), 10, 64)

		_, _, run, canManage, ok := loadEnrollmentContext(w, r, db, slug, runID)
		if !ok {
			return
		}

		backURL := fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments", slug, runID)

		if !canManage {
			SetFlash(w, FlashMessage{Type: "error", Message: enrollmentDenied})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}

		var username string
		if err := db.QueryRow(`SELECT username FROM users WHERE id = ?`, targetUserID).Scan(&username); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}

		db.Exec(`DELETE FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`, runID, targetUserID)

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, run.Title)})
		http.Redirect(w, r, backURL, http.StatusSeeOther)
	}
}

// CourseRunMove moves a participant from one run of the course to another.
// Test results are keyed by test number at the course level, so moving the
// enrollment leaves every recorded result intact (Requirement 3).
func CourseRunMove(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		targetUserID, _ := strconv.ParseInt(r.PathValue("userID"), 10, 64)

		course, _, _, canManage, ok := loadEnrollmentContext(w, r, db, slug, runID)
		if !ok {
			return
		}

		backURL := fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments", slug, runID)

		if !canManage {
			SetFlash(w, FlashMessage{Type: "error", Message: enrollmentDenied})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		targetRunID, _ := strconv.ParseInt(r.FormValue("target_run_id"), 10, 64)

		var username string
		if err := db.QueryRow(`SELECT username FROM users WHERE id = ?`, targetUserID).Scan(&username); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}

		// The participant must currently be enrolled in the source run.
		var enrolledInSource int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`,
			runID, targetUserID).Scan(&enrolledInSource)
		if enrolledInSource == 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant is not enrolled in this run."})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}

		// The target must be another run of this course, and one the participant
		// is not already enrolled in (Requirement 4).
		target, err := loadCourseRun(db, targetRunID, course.ID)
		if err != nil || targetRunID == runID {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid destination run."})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}
		var alreadyInTarget int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`,
			targetRunID, targetUserID).Scan(&alreadyInTarget)
		if alreadyInTarget > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant is already enrolled in that run."})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}

		var seq int
		db.QueryRow(`SELECT sequence FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`,
			runID, targetUserID).Scan(&seq)

		_, err = db.Exec(`INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id, sequence) VALUES (?, ?, ?)`,
			targetUserID, targetRunID, seq)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not move participant."})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}
		db.Exec(`DELETE FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`, runID, targetUserID)

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s to %s.", username, target.Title)})
		http.Redirect(w, r, backURL, http.StatusSeeOther)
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
			NextTestID int64 // the participant's next not-yet-passed test, 0 if none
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
			row.NextTestID = nextNotYetPassedTestID(db, course.ID, row.Reg.UserID)
			registrations = append(registrations, row)
		}

		// All tests of the course, offered by title in the add and change controls.
		tests, _ := loadCourseTests(db, course.ID)

		// Participants of the course, offered by username in the add control.
		type participantOption struct {
			UserID   int64
			Username string
		}
		var participants []participantOption
		pRows, _ := db.Query(`
			SELECT u.id, u.username
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.course_id = ? AND cu2.is_participant = 1
			ORDER BY u.username`, course.ID)
		if pRows != nil {
			for pRows.Next() {
				var p participantOption
				pRows.Scan(&p.UserID, &p.Username)
				participants = append(participants, p)
			}
			pRows.Close()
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
				"Tests":         tests,
				"Participants":  participants,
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
			passedStr := r.FormValue("passed_"+key)
			notes := r.FormValue("notes_"+key)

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

// loadCourseTests returns every test of the course ordered by running number.
func loadCourseTests(db *sql.DB, courseID int64) ([]models.Test, error) {
	rows, err := db.Query(`
		SELECT id, course_id, running_number, title
		FROM tests WHERE course_id = ? ORDER BY running_number ASC`, courseID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var tests []models.Test
	for rows.Next() {
		var t models.Test
		if err := rows.Scan(&t.ID, &t.CourseID, &t.RunningNumber, &t.Title); err != nil {
			continue
		}
		tests = append(tests, t)
	}
	return tests, nil
}

// nextNotYetPassedTestID returns the id of the participant's lowest-numbered
// test in the course for which they have no recorded passing result (attended
// and graded as passed). It returns 0 when every test is already passed.
func nextNotYetPassedTestID(db *sql.DB, courseID, userID int64) int64 {
	passed := make(map[int64]bool)
	pRows, err := db.Query(`
		SELECT DISTINCT tr.test_id
		FROM test_registrations tr
		JOIN test_results res ON res.test_registration_id = tr.id
		JOIN tests t ON t.id = tr.test_id
		WHERE tr.user_id = ? AND t.course_id = ? AND res.attended = 1 AND res.passed = 1`,
		userID, courseID)
	if err == nil {
		for pRows.Next() {
			var id int64
			pRows.Scan(&id)
			passed[id] = true
		}
		pRows.Close()
	}

	tRows, err := db.Query(`SELECT id FROM tests WHERE course_id = ? ORDER BY running_number ASC`, courseID)
	if err != nil {
		return 0
	}
	defer tRows.Close()
	for tRows.Next() {
		var id int64
		tRows.Scan(&id)
		if !passed[id] {
			return id
		}
	}
	return 0
}

// loadResultsTestDate loads a test date and confirms it belongs to the course,
// returning ok=false (after writing 404) otherwise.
func loadResultsTestDate(w http.ResponseWriter, r *http.Request, db *sql.DB, testDateID, courseID int64) (models.TestDate, bool) {
	var td models.TestDate
	err := db.QueryRow(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE id = ?`, testDateID).
		Scan(&td.ID, &td.CourseRunID, &td.ScheduledAt, &td.RegistrationDeadline)
	if err != nil {
		http.NotFound(w, r)
		return td, false
	}
	var runCourseID int64
	db.QueryRow(`SELECT course_id FROM course_runs WHERE id = ?`, td.CourseRunID).Scan(&runCourseID)
	if runCourseID != courseID {
		http.NotFound(w, r)
		return td, false
	}
	return td, true
}

// resolveTestID turns a submitted test_id form value into a concrete course
// test. An empty value falls back to the participant's next not-yet-passed test.
// ok is false (with a flash already set) when no test could be resolved.
func resolveTestID(w http.ResponseWriter, db *sql.DB, courseID, userID int64, raw string) (models.Test, bool) {
	var t models.Test
	raw = strings.TrimSpace(raw)
	var testID int64
	if raw == "" {
		testID = nextNotYetPassedTestID(db, courseID, userID)
		if testID == 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "This participant has already passed every test — choose a test explicitly."})
			return t, false
		}
	} else {
		id, err := strconv.ParseInt(raw, 10, 64)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid test."})
			return t, false
		}
		testID = id
	}
	err := db.QueryRow(`SELECT id, course_id, running_number, title FROM tests WHERE id = ? AND course_id = ?`,
		testID, courseID).Scan(&t.ID, &t.CourseID, &t.RunningNumber, &t.Title)
	if err != nil {
		SetFlash(w, FlashMessage{Type: "error", Message: "That test does not belong to this course."})
		return t, false
	}
	return t, true
}

// AddTestRegistration registers a course participant (a walk-in) for a test on
// the test date whose record-results page the instructor is on. It never creates
// a score or pass/fail; the new registration starts with no result.
func AddTestRegistration(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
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

		td, ok := loadResultsTestDate(w, r, db, testDateID, course.ID)
		if !ok {
			return
		}
		backURL := "/courses/" + slug + "/instructor/test-dates/" + testDateIDStr + "/results/"

		targetUserID, _ := strconv.ParseInt(r.FormValue("user_id"), 10, 64)
		var username string
		err := db.QueryRow(`
			SELECT u.username FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.user_id = ? AND cu2.course_id = ? AND cu2.is_participant = 1`,
			targetUserID, course.ID).Scan(&username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}

		test, ok := resolveTestID(w, db, course.ID, targetUserID, r.FormValue("test_id"))
		if !ok {
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}

		var dupes int
		db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE user_id = ? AND test_id = ? AND test_date_id = ?`,
			targetUserID, test.ID, td.ID).Scan(&dupes)
		if dupes > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already registered for %s on this date.", username, test.Title)})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}

		_, err = db.Exec(`INSERT INTO test_registrations (user_id, test_id, test_date_id) VALUES (?, ?, ?)`,
			targetUserID, test.ID, td.ID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not register participant."})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Registered %s for %s.", username, test.Title)})
		http.Redirect(w, r, backURL, http.StatusSeeOther)
	}
}

// ChangeRegistrationTest re-points an existing registration to a different test
// of the course, on the same test date. Any recorded result stays intact.
func ChangeRegistrationTest(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		testDateIDStr := r.PathValue("id")
		testDateID, _ := strconv.ParseInt(testDateIDStr, 10, 64)
		regID, _ := strconv.ParseInt(r.PathValue("regID"), 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		td, ok := loadResultsTestDate(w, r, db, testDateID, course.ID)
		if !ok {
			return
		}
		backURL := "/courses/" + slug + "/instructor/test-dates/" + testDateIDStr + "/results/"

		// The registration must be one of this test date's registrations.
		var regUserID int64
		var username string
		err := db.QueryRow(`
			SELECT tr.user_id, u.username FROM test_registrations tr
			JOIN users u ON u.id = tr.user_id
			WHERE tr.id = ? AND tr.test_date_id = ?`, regID, td.ID).Scan(&regUserID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Registration not found."})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}

		test, ok := resolveTestID(w, db, course.ID, regUserID, r.FormValue("test_id"))
		if !ok {
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}

		// Refuse when another registration for this participant, test and date
		// already exists (Requirement 9); moving to the current test is a no-op.
		var dupes int
		db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE user_id = ? AND test_id = ? AND test_date_id = ? AND id != ?`,
			regUserID, test.ID, td.ID, regID).Scan(&dupes)
		if dupes > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already registered for %s on this date.", username, test.Title)})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}

		_, err = db.Exec(`UPDATE test_registrations SET test_id = ? WHERE id = ?`, test.ID, regID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not change the registration's test."})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s's registration to %s.", username, test.Title)})
		http.Redirect(w, r, backURL, http.StatusSeeOther)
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

// StudentDetailPage shows a read-only detail page for a specific student,
// gathering their whole history in the course.
func StudentDetailPage(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		studIDStr := r.PathValue("id")
		studID, _ := strconv.ParseInt(studIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Verify the student exists in this course and load their data
		data, err := loadStudentDetailData(db, course, studID)
		if err == sql.ErrNoRows {
			http.NotFound(w, r)
			return
		}
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		tmpl.Render(w, "courses/student_detail.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data:       data,
		})
	}
}

// studentDetail holds all the data needed for the student detail page.
type studentDetail struct {
	User           models.User
	Pace           string
	Statistics     studentStatistics
	CourseRuns     []studentCourseRun
	FinishedUnits  []studentUnitProgress
	InProgressUnits []studentUnitProgress
	TestHistory    []testSitting
}

// studentStatistics holds the headline figures for a student.
type studentStatistics struct {
	RunCount            int
	UnitsDone           int
	TotalUnits          int
	TestsDone           int
	TotalTests          int
	TestFailures        int
	OpenFailures        *int
	DaysSinceLastAttended *int
	HasFutureRegistration bool
	NextTestTitle       string
	StatusLabel         string
	StatusClass         string
}

// studentCourseRun is one course run the student is enrolled in.
type studentCourseRun struct {
	ID        int64
	Title     string
	StartDate string
	EndDate   string
	Status    string
	Sequence  int
}

// studentUnitProgress is a unit with its progress status.
type studentUnitProgress struct {
	RunningNumber int
	Title         string
	FinishedAt    *time.Time
	Status        string // "finished" or "in progress"
}

// testSitting is one test registration (sitting).
type testSitting struct {
	TestTitle    string
	TestDate     time.Time
	Result       *testResultData
	AwaitingOnly bool
}

// testResultData holds recorded result info for a sitting.
type testResultData struct {
	Attended   bool
	Percentage *float64
	Passed     *bool
	Notes      string
}

// loadStudentDetailData gathers all data for the student detail page.
func loadStudentDetailData(db *sql.DB, course *models.Course, userID int64) (map[string]any, error) {
	// Load participant info and pace
	var participant models.User
	var pace string
	err := db.QueryRow(`
		SELECT u.id, u.email, u.username, u.first_name, u.last_name, COALESCE(cu2.pace, 'normal')
		FROM users u
		JOIN course_users cu2 ON cu2.user_id = u.id
		WHERE u.id = ? AND cu2.course_id = ? AND cu2.is_participant = 1`, userID, course.ID).Scan(
		&participant.ID, &participant.Email, &participant.Username,
		&participant.FirstName, &participant.LastName, &pace)
	if err != nil {
		return nil, err
	}

	pc := services.NewProgressCalculator(db, *course)

	// Compute units and tests with status
	units, err := pc.ComputeUnitsWithStatus(userID, pace)
	if err != nil {
		return nil, err
	}
	tests, err := pc.ComputeTestsWithStatus(userID, pace)
	if err != nil {
		return nil, err
	}

	var totalUnits, unitsDone int
	for _, u := range units {
		totalUnits++
		if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
			unitsDone++
		}
	}

	var totalTests, testsDone int
	for _, t := range tests {
		totalTests++
		passed := t.Status == services.StatusPassedOnTime || t.Status == services.StatusPassedLate
		if passed {
			testsDone++
		}
	}

	// Total test failures: count all attended+failed results for this user across ALL tests
	var testFailures int
	db.QueryRow(`
		SELECT COUNT(*) FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND t.course_id = ?
		  AND res.attended = 1 AND res.passed = 0`,
		userID, course.ID).Scan(&testFailures)

	// Course runs count: number of non-demo runs this student is enrolled in
	var runCount int
	db.QueryRow(`
		SELECT COUNT(*) FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'demo'`,
		userID, course.ID).Scan(&runCount)

	// Next test and open failures
	var nextTestTitle string
	var openFailures *int
	nextTestRows, err := db.Query(`
		SELECT t.id FROM tests t
		WHERE t.course_id = ?
		  AND NOT EXISTS (
			SELECT 1 FROM test_registrations tr
			JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.user_id = ? AND tr.test_id = t.id
			  AND res.attended = 1 AND res.passed = 1
		)
		ORDER BY t.running_number ASC
		LIMIT 1`, course.ID, userID)
	if err == nil && nextTestRows != nil {
		for nextTestRows.Next() {
			var nextTestID int64
			nextTestRows.Scan(&nextTestID)
			var title string
			db.QueryRow(`SELECT title FROM tests WHERE id = ?`, nextTestID).Scan(&title)
			nextTestTitle = title

			// Open failures for this test
			var of int
			db.QueryRow(`
				SELECT COUNT(*) FROM test_registrations tr
				JOIN test_results res ON res.test_registration_id = tr.id
				WHERE tr.user_id = ? AND tr.test_id = ?
				  AND res.attended = 1 AND res.passed = 0`,
				userID, nextTestID).Scan(&of)
			openFailures = &of
		}
		nextTestRows.Close()
	}

	// Days since last attended
	var daysSince *int
	berlin, _ := time.LoadLocation("Europe/Berlin")
	now := time.Now().In(berlin)
	var lastAttendedSQL sql.NullString
	err = db.QueryRow(`
		SELECT MAX(td.scheduled_at) FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		JOIN test_dates td ON td.id = tr.test_date_id
		JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND t.course_id = ? AND res.attended = 1`,
		userID, course.ID).Scan(&lastAttendedSQL)
	if err == nil && lastAttendedSQL.Valid {
		attendedTime, parseErr := time.Parse("2006-01-02T15:04:05.999999999-07:00", lastAttendedSQL.String)
		if parseErr != nil {
			attendedTime, parseErr = time.Parse("2006-01-02T15:04:05-07:00", lastAttendedSQL.String)
		}
		if parseErr == nil {
			daysSinceInt := int(now.Sub(attendedTime.In(berlin)).Hours() / 24)
			daysSince = &daysSinceInt
		}
	}

	// Registered ahead: any registration for a future test_date
	var hasFutureRegistration bool
	var futureCount int
	db.QueryRow(`
		SELECT COUNT(*) FROM test_registrations tr
		JOIN test_dates td ON td.id = tr.test_date_id
		WHERE tr.user_id = ? AND td.scheduled_at > datetime('now')`,
		userID).Scan(&futureCount)
	hasFutureRegistration = futureCount > 0

	// Overall status
	status, _ := pc.ParticipantStatus(userID, pace)
	statusLabel, statusClass := participantStatusBadge(status)

	statistics := studentStatistics{
		RunCount:            runCount,
		UnitsDone:           unitsDone,
		TotalUnits:          totalUnits,
		TestsDone:           testsDone,
		TotalTests:          totalTests,
		TestFailures:        testFailures,
		OpenFailures:        openFailures,
		DaysSinceLastAttended: daysSince,
		HasFutureRegistration: hasFutureRegistration,
		NextTestTitle:       nextTestTitle,
		StatusLabel:         statusLabel,
		StatusClass:         statusClass,
	}

	// Course runs the student is enrolled in
	var courseRuns []studentCourseRun
	runRows, err := db.Query(`
		SELECT cr.id, cr.title, cr.start_date, cr.end_date, cr.status, cre.sequence
		FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		WHERE cre.user_id = ? AND cr.course_id = ?
		ORDER BY cre.sequence ASC`, userID, course.ID)
	if err == nil && runRows != nil {
		for runRows.Next() {
			var cr studentCourseRun
			runRows.Scan(&cr.ID, &cr.Title, &cr.StartDate, &cr.EndDate, &cr.Status, &cr.Sequence)
			courseRuns = append(courseRuns, cr)
		}
		runRows.Close()
	}

	// Unit progress: finished and in-progress units
	var finishedUnits []studentUnitProgress
	var inProgressUnits []studentUnitProgress
	for _, u := range units {
		prog := studentUnitProgress{
			RunningNumber: u.Unit.RunningNumber,
			Title:         u.Unit.Title,
			Status:        "in progress",
		}
		if u.Progress != nil && u.Progress.FinishedAt != nil {
			finishDate := *u.Progress.FinishedAt
			prog.Status = "finished"
			prog.FinishedAt = &finishDate
			finishedUnits = append(finishedUnits, prog)
		} else if u.Progress != nil && u.Progress.StartedAt != nil {
			inProgressUnits = append(inProgressUnits, prog)
		}
	}

	// Test history: all registrations for this student in this course
	var testHistory []testSitting
	regRows, err := db.Query(`
		SELECT tr.id, t.title, td.scheduled_at,
		       res.attended, res.percentage, res.passed, res.notes
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		JOIN test_dates td ON td.id = tr.test_date_id
		LEFT JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND t.course_id = ?
		ORDER BY td.scheduled_at ASC, t.running_number ASC`, userID, course.ID)
	if err == nil && regRows != nil {
		for regRows.Next() {
			var sitting testSitting
			var attended sql.NullInt64
			var percentage sql.NullFloat64
			var passed sql.NullInt64
			var notes string
			var regID int64

			regRows.Scan(&regID, &sitting.TestTitle,
				&sitting.TestDate, &attended, &percentage, &passed, &notes)

			if attended.Valid {
				sitting.Result = &testResultData{
					Attended:   attended.Int64 == 1,
					Passed:     nil,
					Percentage: nil,
					Notes:      notes,
				}
				if percentage.Valid {
					pct := percentage.Float64
					sitting.Result.Percentage = &pct
				}
				if passed.Valid {
					p := passed.Int64 == 1
					sitting.Result.Passed = &p
				}
			} else {
				sitting.AwaitingOnly = true
			}
			testHistory = append(testHistory, sitting)
		}
		regRows.Close()
	}

	return map[string]any{
		"Participant":    participant,
		"Pace":         pace,
		"Statistics":     statistics,
		"CourseRuns":     courseRuns,
		"FinishedUnits":  finishedUnits,
		"InProgressUnits": inProgressUnits,
		"TestHistory":    testHistory,
	}, nil
}
