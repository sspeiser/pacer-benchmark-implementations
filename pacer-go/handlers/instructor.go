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

// loadActiveInstructorRuns returns active course runs for the given course
// where the given user is the assigned instructor.
func loadActiveInstructorRuns(db *sql.DB, courseID, userID int64) []InstructorRunLink {
	rows, err := db.Query(`
		SELECT id, title FROM course_runs
		WHERE course_id = ? AND instructor_id = ? AND status = 'active'
		ORDER BY start_date ASC`, courseID, userID)
	if err != nil {
		return nil
	}
	defer rows.Close()
	var runs []InstructorRunLink
	for rows.Next() {
		var r InstructorRunLink
		if err := rows.Scan(&r.ID, &r.Title); err != nil {
			continue
		}
		runs = append(runs, r)
	}
	return runs
}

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

// isAuthorized checks if the user may mutate course data. A user is authorized
// if they are an instructor of the course or a staff user.
func isAuthorized(user *models.User, db *sql.DB, courseID int64) bool {
	if user.IsStaff {
		return true
	}
	var isInstructor int
	db.QueryRow(`SELECT COUNT(*) FROM course_users WHERE user_id = ? AND course_id = ? AND is_instructor = 1`,
		user.ID, courseID).Scan(&isInstructor)
	return isInstructor > 0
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
			ActiveRuns: loadActiveInstructorRuns(db, course.ID, user.ID),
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
			ActiveRuns: loadActiveInstructorRuns(db, course.ID, user.ID),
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
			ActiveRuns: loadActiveInstructorRuns(db, course.ID, user.ID),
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
			ActiveRuns: loadActiveInstructorRuns(db, course.ID, user.ID),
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
			          JOIN users u ON u.id = cre.user_id
			          WHERE cre.course_run_id = cr.id AND u.is_staff = 0),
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
			ActiveRuns: loadActiveInstructorRuns(db, course.ID, user.ID),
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
		ActiveRuns: loadActiveInstructorRuns(db, course.ID, MustGetUser(r).ID),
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
		user := MustGetUser(r)
		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if !isAuthorized(user, db, course.ID) {
			SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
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
		user := MustGetUser(r)
		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if !isAuthorized(user, db, course.ID) {
			SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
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
		user := MustGetUser(r)
		course, _, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if !isAuthorized(user, db, course.ID) {
			SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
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
		_, err = db.Exec(`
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
		user := MustGetUser(r)
		course, _, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if !isAuthorized(user, db, course.ID) {
			SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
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
		_, err = db.Exec(`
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
			ActiveRuns: loadActiveInstructorRuns(db, course.ID, user.ID),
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
			ActiveRuns: loadActiveInstructorRuns(db, course.ID, user.ID),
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
			ActiveRuns: loadActiveInstructorRuns(db, course.ID, user.ID),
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
			Reg                   models.TestRegistration
			User                  models.User
			Test                  models.Test
			Result                *models.TestResult
			NextNotYetPassedTest  *models.Test
		}

		rows, err := db.Query(`
			SELECT tr.id, tr.user_id, tr.test_id, tr.test_date_id,
			       u.email, u.first_name, u.last_name, u.username,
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
				&row.User.Email, &row.User.FirstName, &row.User.LastName, &row.User.Username,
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
			// Find next not-yet-passed test for this participant
			row.NextNotYetPassedTest = loadNextNotYetPassedTest(db, course.ID, row.Reg.UserID)
			registrations = append(registrations, row)
		}

		// Load course participants NOT registered for this test date
		type CandidateParticipant struct {
			User                  models.User
			NextNotYetPassedTest  *models.Test
		}
		candRows, err := db.Query(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.course_id = ? AND cu2.is_participant = 1
			AND NOT EXISTS (
				SELECT 1 FROM test_registrations tr2
				WHERE tr2.user_id = u.id AND tr2.test_date_id = ?
			)
			ORDER BY u.username`, course.ID, testDateID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var candidates []CandidateParticipant
		if candRows != nil {
			for candRows.Next() {
				var cp CandidateParticipant
				candRows.Scan(&cp.User.ID, &cp.User.Email, &cp.User.Username, &cp.User.FirstName, &cp.User.LastName)
				cp.NextNotYetPassedTest = loadNextNotYetPassedTest(db, course.ID, cp.User.ID)
				candidates = append(candidates, cp)
			}
			candRows.Close()
		}

		// Load all tests for the course
		var tests []models.Test
		testRows, err := db.Query(`SELECT id, running_number, title FROM tests WHERE course_id = ? ORDER BY running_number`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		if testRows != nil {
			for testRows.Next() {
				var t models.Test
				testRows.Scan(&t.ID, &t.RunningNumber, &t.Title)
				tests = append(tests, t)
			}
			testRows.Close()
		}

		tmpl.Render(w, "courses/record_test_results.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			ActiveRuns: loadActiveInstructorRuns(db, course.ID, user.ID),
			Data: map[string]any{
				"TestDate":        td,
				"Registrations":   registrations,
				"Candidates":      candidates,
				"Tests":           tests,
			},
		})
	}
}

// loadNextNotYetPassedTest returns the lowest-numbered test for which the user
// has no recorded passing result, or nil if all tests are passed.
func loadNextNotYetPassedTest(db *sql.DB, courseID, userID int64) *models.Test {
	var t models.Test
	err := db.QueryRow(`
		SELECT t.id FROM tests t
		WHERE t.course_id = ?
		AND NOT EXISTS (
			SELECT 1 FROM test_registrations tr
			JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.user_id = ? AND tr.test_id = t.id AND res.passed = 1
		)
		ORDER BY t.running_number ASC LIMIT 1`,
		courseID, userID).Scan(&t.ID)
	if err != nil {
		return nil
	}
	db.QueryRow(`SELECT id, running_number, title FROM tests WHERE id = ?`, t.ID).
		Scan(&t.ID, &t.RunningNumber, &t.Title)
	return &t
}

// AddWalkInPost adds a participant as a walk-in registration for the chosen test on this date.
func AddWalkInPost(db *sql.DB) http.HandlerFunc {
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

		userIDStr := r.FormValue("participant_id")
		testIDStr := r.FormValue("test_id")

		userID, err := strconv.ParseInt(userIDStr, 10, 64)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid participant selected."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
			return
		}

		// If no test explicitly chosen, default to next not-yet-passed test
		testID, _ := strconv.ParseInt(testIDStr, 10, 64)
		if testID == 0 {
			nextTest := loadNextNotYetPassedTest(db, course.ID, userID)
			if nextTest != nil {
				testID = nextTest.ID
			} else {
				SetFlash(w, FlashMessage{Type: "error", Message: "Participant has passed all tests; select a test explicitly."})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
				return
			}
		}

		// Verify test belongs to course
		var courseTestID int64
		err = db.QueryRow(`SELECT id FROM tests WHERE id = ? AND course_id = ?`, testID, course.ID).Scan(&courseTestID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid test selected."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
			return
		}

		// Verify test date exists and belongs to course
		var tdCourseID int64
		err = db.QueryRow(`SELECT cr.course_id FROM test_dates td JOIN course_runs cr ON cr.id = td.course_run_id WHERE td.id = ?`, testDateID).Scan(&tdCourseID)
		if err != nil || tdCourseID != course.ID {
			http.NotFound(w, r)
			return
		}

		// Insert registration (will fail with UNIQUE constraint if duplicate)
		result, err := db.Exec(`
			INSERT INTO test_registrations (user_id, test_id, test_date_id)
			VALUES (?, ?, ?)`, userID, testID, testDateID)
		if err != nil {
			// Check for UNIQUE constraint violation
			if strings.Contains(err.Error(), "UNIQUE") || strings.Contains(err.Error(), "constraint") {
				// Load participant username and test title for the message
				var username, testTitle string
				db.QueryRow(`SELECT username FROM users WHERE id = ?`, userID).Scan(&username)
				db.QueryRow(`SELECT title FROM tests WHERE id = ?`, testID).Scan(&testTitle)
				SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already registered for %s on this date.", username, testTitle)})
			} else {
				SetFlash(w, FlashMessage{Type: "error", Message: "Could not register participant."})
			}
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
			return
		}
		_ = result

		// Load participant username and test title for success message
		var username, testTitle string
		db.QueryRow(`SELECT username FROM users WHERE id = ?`, userID).Scan(&username)
		db.QueryRow(`SELECT title FROM tests WHERE id = ?`, testID).Scan(&testTitle)
		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Registered %s for %s.", username, testTitle)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
	}
}

// ChangeRegistrationTestPost changes which test a registration is for (same test date).
func ChangeRegistrationTestPost(db *sql.DB) http.HandlerFunc {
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

		regIDStr := r.FormValue("registration_id")
		if regIDStr == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "No registration selected."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
			return
		}

		regID, err := strconv.ParseInt(regIDStr, 10, 64)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid registration."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
			return
		}

		testIDStr := r.FormValue("new_test_id")
		newTestID, _ := strconv.ParseInt(testIDStr, 10, 64)

		// Find the user of this registration
		var userID int64
		err = db.QueryRow(`SELECT user_id FROM test_registrations WHERE id = ? AND test_date_id = ?`, regID, testDateID).Scan(&userID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Registration not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
			return
		}

		// If no test explicitly chosen, default to next not-yet-passed test for the participant
		if newTestID == 0 {
			nextTest := loadNextNotYetPassedTest(db, course.ID, userID)
			if nextTest != nil {
				newTestID = nextTest.ID
			} else {
				SetFlash(w, FlashMessage{Type: "error", Message: "Participant has passed all tests; select a test explicitly."})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
				return
			}
		}

		// Verify test belongs to course
		var courseTestID int64
		err = db.QueryRow(`SELECT id FROM tests WHERE id = ? AND course_id = ?`, newTestID, course.ID).Scan(&courseTestID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid test selected."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
			return
		}

		// Check if registration already exists for this user+test+date (duplicate)
		var existing int
		db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE user_id = ? AND test_id = ? AND test_date_id = ?`,
			userID, newTestID, testDateID).Scan(&existing)
		if existing > 0 {
			var username, testTitle string
			db.QueryRow(`SELECT username FROM users WHERE id = ?`, userID).Scan(&username)
			db.QueryRow(`SELECT title FROM tests WHERE id = ?`, newTestID).Scan(&testTitle)
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already registered for %s on this date.", username, testTitle)})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
			return
		}

		// Update the registration to point to the new test
		db.Exec(`UPDATE test_registrations SET test_id = ? WHERE id = ?`, newTestID, regID)

		// Load participant username and new test title for success message
		var username, testTitle string
		db.QueryRow(`SELECT username FROM users WHERE id = ?`, userID).Scan(&username)
		db.QueryRow(`SELECT title FROM tests WHERE id = ?`, newTestID).Scan(&testTitle)
		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s to %s.", username, testTitle)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
	}
}

// RecordTestResultsPost handles saving results and changing a registration's test.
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

		// Check if this is a change-test action (standalone form posts registration_id + new_test_id)
		regIDStr := r.FormValue("registration_id")
		if regIDStr != "" {
			handleChangeRegistration(db, w, r, slug, testDateIDStr, testDateID, course, user.ID, regIDStr)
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
					percentage = COALESCE(excluded.percentage, test_results.percentage),
					passed = COALESCE(excluded.passed, test_results.passed),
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

// handleChangeRegistration changes which test a registration is for (same test date).
func handleChangeRegistration(db *sql.DB, w http.ResponseWriter, r *http.Request, slug, testDateIDStr string,
	testDateID int64, course *models.Course, currentUserID int64, regIDStr string) {

	regID, err := strconv.ParseInt(regIDStr, 10, 64)
	if err != nil {
		SetFlash(w, FlashMessage{Type: "error", Message: "Invalid registration."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
		return
	}

	testIDStr := r.FormValue("new_test_id")
	newTestID, _ := strconv.ParseInt(testIDStr, 10, 64)

	// Find the user of this registration
	var userID int64
	err = db.QueryRow(`SELECT user_id FROM test_registrations WHERE id = ? AND test_date_id = ?`, regID, testDateID).Scan(&userID)
	if err != nil {
		SetFlash(w, FlashMessage{Type: "error", Message: "Registration not found."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
		return
	}

	// If no test explicitly chosen, default to next not-yet-passed test for the participant
	if newTestID == 0 {
		nextTest := loadNextNotYetPassedTest(db, course.ID, userID)
		if nextTest != nil {
			newTestID = nextTest.ID
		} else {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant has passed all tests; select a test explicitly."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
			return
		}
	}

	// Verify test belongs to course
	var courseTestID int64
	err = db.QueryRow(`SELECT id FROM tests WHERE id = ? AND course_id = ?`, newTestID, course.ID).Scan(&courseTestID)
	if err != nil {
		SetFlash(w, FlashMessage{Type: "error", Message: "Invalid test selected."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
		return
	}

	// Check if registration already exists for this user+test+date (duplicate)
	var existing int
	db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE user_id = ? AND test_id = ? AND test_date_id = ?`,
		userID, newTestID, testDateID).Scan(&existing)
	if existing > 0 {
		var username, testTitle string
		db.QueryRow(`SELECT username FROM users WHERE id = ?`, userID).Scan(&username)
		db.QueryRow(`SELECT title FROM tests WHERE id = ?`, newTestID).Scan(&testTitle)
		SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already registered for %s on this date.", username, testTitle)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
		return
	}

	// Update the registration to point to the new test
	db.Exec(`UPDATE test_registrations SET test_id = ? WHERE id = ?`, newTestID, regID)

	// Load participant username and new test title for success message
	var username, testTitle string
	db.QueryRow(`SELECT username FROM users WHERE id = ?`, userID).Scan(&username)
	db.QueryRow(`SELECT title FROM tests WHERE id = ?`, newTestID).Scan(&testTitle)
	SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s to %s.", username, testTitle)})
	http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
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

// runParticipantRow holds the data for one participant on a run's overview page.
type runParticipantRow struct {
	UserID       int64
	CourseUserID int64
	Username     string
	Email        string
	FirstName    string
	LastName     string
	Pace         string
	CourseRuns   int // number of non-Demo runs the participant is enrolled in
	UnitsDone    int
	TotalUnits   int
	TestsDone    int // distinct tests passed across non-Demo runs
	TotalTests   int
	Failed       int // distinct tests with only failed results across non-Demo runs
	Status       string
	NextUnit     string
	NextTest     string
}

// CourseRunOverview shows the participant overview for a single course run.
func CourseRunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Total units and tests for the course
		var totalUnits, totalTests int
		db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&totalUnits)
		db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id = ?`, course.ID).Scan(&totalTests)

		// Load participants enrolled in this run (exclude staff)
		rows, err := db.Query(`
			SELECT cu.id, u.id, u.email, u.username, u.first_name, u.last_name, cu.pace
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			JOIN course_users cu ON cu.user_id = u.id AND cu.course_id = ?
			WHERE cre.course_run_id = ? AND u.is_staff = 0
			ORDER BY u.last_name, u.first_name`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		pc := services.NewProgressCalculator(db, *course)
		var participants []runParticipantRow
		for rows.Next() {
			var rp runParticipantRow
			if err := rows.Scan(&rp.CourseUserID, &rp.UserID, &rp.Email, &rp.Username, &rp.FirstName, &rp.LastName, &rp.Pace); err != nil {
				continue
			}
			rp.TotalUnits = totalUnits
			rp.TotalTests = totalTests

			// Count completed units
			db.QueryRow(`
				SELECT COUNT(*) FROM unit_progress up
				JOIN units u ON u.id = up.unit_id
				WHERE up.user_id = ? AND u.course_id = ? AND up.finished_at IS NOT NULL`,
				rp.UserID, course.ID).Scan(&rp.UnitsDone)

			// Count course runs (non-Demo only) participant is enrolled in
			db.QueryRow(`
				SELECT COUNT(*) FROM course_run_enrollments cre
				JOIN course_runs cr ON cr.id = cre.course_run_id
				WHERE cre.user_id = ? AND cr.status != 'demo'`,
				rp.UserID).Scan(&rp.CourseRuns)

			// Count completed tests: distinct test numbers passed across non-Demo runs
			db.QueryRow(`
				SELECT COUNT(*) FROM (
					SELECT t.running_number
					FROM test_registrations tr
					JOIN test_results res ON res.test_registration_id = tr.id
					JOIN tests t ON t.id = tr.test_id
					JOIN test_dates td ON td.id = tr.test_date_id
					JOIN course_runs cr ON cr.id = td.course_run_id
					WHERE tr.user_id = ? AND cr.course_id = ? AND cr.status != 'demo' AND res.passed = 1
					GROUP BY t.running_number
				)`,
				rp.UserID, course.ID).Scan(&rp.TestsDone)

			// Count failed tests: distinct test numbers where the student attended
			// and was graded as failing, across non-Demo runs.
			db.QueryRow(`
				SELECT COUNT(*) FROM (
					SELECT t.running_number
					FROM test_registrations tr
					JOIN test_results res ON res.test_registration_id = tr.id
					JOIN tests t ON t.id = tr.test_id
					JOIN test_dates td ON td.id = tr.test_date_id
					JOIN course_runs cr ON cr.id = td.course_run_id
					WHERE tr.user_id = ? AND cr.course_id = ? AND cr.status != 'demo'
					  AND res.attended = 1 AND res.passed = 0
					GROUP BY t.running_number
				)`,
				rp.UserID, course.ID).Scan(&rp.Failed)

			// Compute RAG status
			status, _ := pc.ParticipantStatus(rp.UserID, rp.Pace)
			rp.Status = status

			// Find next incomplete unit
			var nextUnitID int64
			var nextUnitRN int
			err := db.QueryRow(`
				SELECT u.id, u.running_number FROM units u
				WHERE u.course_id = ?
				AND (SELECT finished_at FROM unit_progress WHERE user_id = ? AND unit_id = u.id) IS NULL
				ORDER BY u.running_number ASC LIMIT 1`,
				course.ID, rp.UserID).Scan(&nextUnitID, &nextUnitRN)
			if err == nil {
				var nextTitle string
				db.QueryRow(`SELECT title FROM units WHERE id = ?`, nextUnitID).Scan(&nextTitle)
				rp.NextUnit = fmt.Sprintf("Unit %d: %s", nextUnitRN, nextTitle)
			} else {
				rp.NextUnit = "—"
			}

			// Find next test without passing result
			var nextTestID int64
			err = db.QueryRow(`
				SELECT t.id FROM tests t
				WHERE t.course_id = ?
				AND NOT EXISTS (
					SELECT 1 FROM test_registrations tr
					JOIN test_results res ON res.test_registration_id = tr.id
					WHERE tr.user_id = ? AND tr.test_id = t.id AND res.passed = 1
				)
				ORDER BY t.running_number ASC LIMIT 1`,
				course.ID, rp.UserID).Scan(&nextTestID)
			if err == nil {
				var nextTitle string
				db.QueryRow(`SELECT title FROM tests WHERE id = ?`, nextTestID).Scan(&nextTitle)
				rp.NextTest = nextTitle
			} else {
				rp.NextTest = "—"
			}

			participants = append(participants, rp)
		}

		// CSV export
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="run_%d_participants.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Username", "Course runs", "Email", "Units Done", "Total Units", "Tests Done", "Total Tests", "Failed", "Status", "Next Unit", "Next Test"})
			for _, p := range participants {
				cw.Write([]string{
					p.Username, strconv.Itoa(p.CourseRuns), p.Email,
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.TestsDone), strconv.Itoa(p.TotalTests),
					strconv.Itoa(p.Failed),
					ragStatusLabel(p.Status),
					p.NextUnit, p.NextTest,
				})
			}
			cw.Flush()
			return
		}

		// Load instructor name if set
		var instructorName string
		if run.InstructorID != nil {
			db.QueryRow(`SELECT username FROM users WHERE id = ?`, *run.InstructorID).Scan(&instructorName)
		}

		tmpl.Render(w, "courses/run_overview.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			ActiveRuns: loadActiveInstructorRuns(db, course.ID, user.ID),
			Data: map[string]any{
				"Run":            run,
				"InstructorName": instructorName,
				"Participants":   participants,
				"TotalUnits":     totalUnits,
				"TotalTests":     totalTests,
			},
		})
	}
}

// ragStatusLabel returns the display label for a participant RAG status.
func ragStatusLabel(status string) string {
	switch status {
	case services.ParticipantGreen:
		return "On track"
	case services.ParticipantYellow:
		return "Behind"
	case services.ParticipantRed:
		return "At risk"
	default:
		return "On track"
	}
}

// ragStatusClass returns the CSS class for a participant RAG status.
func ragStatusClass(status string) string {
	switch status {
	case services.ParticipantGreen:
		return "status-green"
	case services.ParticipantYellow:
		return "status-yellow"
	case services.ParticipantRed:
		return "status-red"
	default:
		return "status-green"
	}
}

// CourseRunEnrollmentsPage shows the enrollments for a single course run.
func CourseRunEnrollmentsPage(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}

		authorized := isAuthorized(user, db, course.ID)

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Participants already enrolled in this run (exclude staff)
		type EnrolledParticipant struct {
			CourseUserID    int64
			UserID          int64
			Username        string
			Email           string
			FirstName       string
			LastName        string
			MoveCandidateRuns []InstructorRunLink
		}
		rows, err := db.Query(`
			SELECT cu.id, u.id, u.username, u.email, u.first_name, u.last_name
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			JOIN course_users cu ON cu.user_id = u.id AND cu.course_id = ?
			WHERE cre.course_run_id = ? AND u.is_staff = 0
			ORDER BY u.last_name, u.first_name`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var enrolled []EnrolledParticipant
		for rows.Next() {
			var ep EnrolledParticipant
			rows.Scan(&ep.CourseUserID, &ep.UserID, &ep.Username, &ep.Email, &ep.FirstName, &ep.LastName)

			// Find runs this participant is NOT enrolled in (move candidates)
			// Exclude the current run since they're being moved FROM it
			moveRows, _ := db.Query(`
				SELECT cr.id, cr.title FROM course_runs cr
				WHERE cr.course_id = ? AND cr.status != 'demo'
				  AND cr.id != ?
				  AND NOT EXISTS (
					SELECT 1 FROM course_run_enrollments cre2
					WHERE cre2.user_id = ? AND cre2.course_run_id = cr.id
				  )
				ORDER BY cr.title`, course.ID, runID, ep.UserID)
			if moveRows != nil {
				for moveRows.Next() {
					var opt InstructorRunLink
					moveRows.Scan(&opt.ID, &opt.Title)
					ep.MoveCandidateRuns = append(ep.MoveCandidateRuns, opt)
				}
				moveRows.Close()
			}

			enrolled = append(enrolled, ep)
		}

		// Participants NOT enrolled in this run (candidates for enrollment)
		candidates, err := db.Query(`
			SELECT cu.id, u.id, u.username, u.email, u.first_name, u.last_name
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.is_participant = 1
			AND NOT EXISTS (
				SELECT 1 FROM course_run_enrollments cre
				WHERE cre.user_id = cu.user_id AND cre.course_run_id = ?
			)
			ORDER BY u.last_name, u.first_name`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer candidates.Close()

		type CandidateParticipant struct {
			CourseUserID int64
			UserID       int64
			Username     string
			Email        string
			FirstName    string
			LastName     string
		}
		var candidateList []CandidateParticipant
		for candidates.Next() {
			var cp CandidateParticipant
			candidates.Scan(&cp.CourseUserID, &cp.UserID, &cp.Username, &cp.Email, &cp.FirstName, &cp.LastName)
			candidateList = append(candidateList, cp)
		}

		tmpl.Render(w, "courses/run_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			ActiveRuns: loadActiveInstructorRuns(db, course.ID, user.ID),
			Data: map[string]any{
				"Run":        run,
				"Enrolled":   enrolled,
				"Candidates": candidateList,
				"Authorized": authorized,
			},
		})
	}
}

// EnrollParticipantInRun enrolls a course participant into the given run.
func EnrollParticipantInRun(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		user := MustGetUser(r)
		course, _, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if !isAuthorized(user, db, course.ID) {
			SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		// Verify run exists and belongs to this course
		if _, err := loadCourseRun(db, runID, course.ID); err != nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		courseUserID, _ := strconv.ParseInt(r.FormValue("course_user_id"), 10, 64)

		// Find the user associated with this course_user
		var userID int64
		var username string
		err = db.QueryRow(`
			SELECT u.id, u.username FROM users u
			JOIN course_users cu ON cu.user_id = u.id
			WHERE cu.id = ? AND cu.course_id = ?`, courseUserID, course.ID).Scan(&userID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		// Load run title for the message
		var runTitle string
		db.QueryRow(`SELECT title FROM course_runs WHERE id = ?`, runID).Scan(&runTitle)

		// Insert enrollment (ignore if already enrolled)
		result, err := db.Exec(`
			INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id, sequence)
			SELECT ?, cr.id, (SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ?)+1
			FROM course_runs cr WHERE cr.id = ?`, userID, userID, runID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll participant."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		rowsAffected, _ := result.RowsAffected()
		if rowsAffected > 0 {
			SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, runTitle)})
		} else {
			SetFlash(w, FlashMessage{Type: "info", Message: fmt.Sprintf("%s is already enrolled in %s.", username, runTitle)})
		}
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
	}
}

// RemoveParticipantFromRun removes a participant from the given run.
func RemoveParticipantFromRun(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		courseUserIDStr := r.PathValue("courseUserID")
		courseUserID, _ := strconv.ParseInt(courseUserIDStr, 10, 64)

		user := MustGetUser(r)
		course, _, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if !isAuthorized(user, db, course.ID) {
			SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		// Verify run exists and belongs to this course
		if _, err := loadCourseRun(db, runID, course.ID); err != nil {
			http.NotFound(w, r)
			return
		}

		// Find the user associated with this course_user and their username
		var userID int64
		var username string
		err = db.QueryRow(`
			SELECT u.id, u.username FROM users u
			JOIN course_users cu ON cu.user_id = u.id
			WHERE cu.id = ? AND cu.course_id = ?`, courseUserID, course.ID).Scan(&userID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		// Load run title for the message
		var runTitle string
		db.QueryRow(`SELECT title FROM course_runs WHERE id = ?`, runID).Scan(&runTitle)

		// Remove enrollment
		db.Exec(`DELETE FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`, userID, runID)

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, runTitle)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
	}
}

// MoveParticipantInRun moves a participant from one run to another.
func MoveParticipantInRun(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		sourceRunID, _ := strconv.ParseInt(runIDStr, 10, 64)
		courseUserIDStr := r.PathValue("courseUserID")
		courseUserID, _ := strconv.ParseInt(courseUserIDStr, 10, 64)

		user := MustGetUser(r)
		course, _, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if !isAuthorized(user, db, course.ID) {
			SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		// Verify source run exists and belongs to this course
		if _, err := loadCourseRun(db, sourceRunID, course.ID); err != nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		targetRunID, _ := strconv.ParseInt(r.FormValue("target_run_id"), 10, 64)

		// Verify target run belongs to this course
		targetRun, err := loadCourseRun(db, targetRunID, course.ID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Target run not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		// Find the user associated with this course_user and their username
		var userID int64
		var username string
		err = db.QueryRow(`
			SELECT u.id, u.username FROM users u
			JOIN course_users cu ON cu.user_id = u.id
			WHERE cu.id = ? AND cu.course_id = ?`, courseUserID, course.ID).Scan(&userID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		// Remove from source run
		db.Exec(`DELETE FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`, userID, sourceRunID)

		// Count existing enrollments to set sequence
		var seq int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ?`, userID).Scan(&seq)

		// Add to target run (ignore if already enrolled — shouldn't happen due to UI filtering)
		db.Exec(`
			INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id, sequence)
			VALUES (?, ?, ?)`, userID, targetRunID, seq+1)

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s to %s.", username, targetRun.Title)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
	}
}
