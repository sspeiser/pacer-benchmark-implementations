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

// canChangeEnrollments checks if the user can modify enrollments (instructor of course or staff).
// Returns course, courseUser (may be nil for staff not in course_users), and whether they can change enrollments.
func canChangeEnrollments(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser, bool) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil, false
	}
	// Staff users or instructors can change enrollments
	canChange := user.IsStaff || (cu != nil && cu.IsInstructor)
	return course, cu, canChange
}

// requireAdminPermission checks if the user has permission to modify course run data.
// Requires instructor of course or staff status. Returns course and courseUser or error.
func requireAdminPermission(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil
	}
	// Staff or instructor required
	if !user.IsStaff && (cu == nil || !cu.IsInstructor) {
		http.Error(w, "forbidden", http.StatusForbidden)
		return nil, nil
	}
	return course, cu
}

// requireEnrollmentChangePermission checks if the user can modify enrollments.
// For POST handlers: redirects back to enrollments page with error message if not authorized.
func requireEnrollmentChangePermission(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string, runID int64) (*models.Course, bool) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, false
	}
	// Staff or instructor can change enrollments
	canChange := user.IsStaff || (cu != nil && cu.IsInstructor)
	if !canChange {
		SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/enrollments", http.StatusFound)
		return nil, false
	}
	return course, true
}

// getActiveAssignedRuns returns all Active runs where the signed-in user is the assigned instructor.
func getActiveAssignedRuns(db *sql.DB, slug string, userID int64) ([]models.CourseRun, error) {
	course, _, err := LoadCourseAndCourseUser(db, slug, userID)
	if err != nil || course == nil {
		return nil, err
	}
	rows, err := db.Query(`
		SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date,
		       cr.weeks, cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
		       cr.semester, cr.study_program, cr.course_level, cr.instructor_id, cr.status
		FROM course_runs cr
		WHERE cr.course_id = ? AND cr.instructor_id = ? AND cr.status = 'active'
		ORDER BY cr.title ASC`, course.ID, userID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var runs []models.CourseRun
	for rows.Next() {
		var run models.CourseRun
		var excludedJSON string
		var instructorID sql.NullInt64
		if err := rows.Scan(
			&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.EndDate,
			&run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
			&run.Semester, &run.StudyProgram, &run.CourseLevel, &instructorID, &run.Status,
		); err != nil {
			continue
		}
		json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
		if instructorID.Valid {
			run.InstructorID = &instructorID.Int64
		}
		runs = append(runs, run)
	}
	return runs, rows.Err()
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

		// Active runs for sidebar
		activeRuns, _ := getActiveAssignedRuns(db, slug, user.ID)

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
				"ActiveRuns":       activeRuns,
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
				"ActiveRuns":   func() []models.CourseRun { ar, _ := getActiveAssignedRuns(db, slug, user.ID); return ar }(),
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
				"Requests":   requests,
				"ActiveRuns": func() []models.CourseRun { ar, _ := getActiveAssignedRuns(db, slug, user.ID); return ar }(),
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
				"ActiveRuns":   func() []models.CourseRun { ar, _ := getActiveAssignedRuns(db, slug, user.ID); return ar }(),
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
			       CASE WHEN cr.status = 'demo' THEN 0
			          ELSE (SELECT COUNT(*) FROM course_run_enrollments cre
			                JOIN users u ON u.id = cre.user_id
			                WHERE cre.course_run_id = cr.id AND u.is_staff = 0)
			      END AS enrolled_count,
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
				"ActiveRuns":   func() []models.CourseRun { ar, _ := getActiveAssignedRuns(db, slug, user.ID); return ar }(),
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
	slug string, course *models.Course, cu *models.CourseUser, run models.CourseRun, heading, action string) {
	user := MustGetUser(r)
	activeRuns, _ := getActiveAssignedRuns(db, slug, user.ID)
	tmpl.Render(w, "courses/course_run_form.html", PageData{
		User:       user,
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
			"ActiveRuns":    activeRuns,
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
		renderCourseRunForm(w, r, db, tmpl, slug, course, cu, run, "Create course run", action)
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
		renderCourseRunForm(w, r, db, tmpl, slug, course, cu, *run, "Edit course run", action)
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

// CourseRunOverview shows the overview page for a course run: headings with title,
// instructor name, status badge, links to schedule/test-dates/enrollments,
// and a participant table with each enrolled person's progress info.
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

		// Load assigned instructor name
		var instructorName sql.NullString
		db.QueryRow(`SELECT username FROM users WHERE id = ?`, run.InstructorIDValue()).Scan(&instructorName)

		// Total units for percentage calculations
		var totalUnits int
		db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&totalUnits)

		type ParticipantOverviewRow struct {
			ID            int64
			Username      string
			Email         string
			FirstName     string
			LastName      string
			Pace          string
			CourseRuns    int
			UnitsDone     int
			TotalUnits    int
			TestsDone     int
			TotalTests    int
			FailedTests   int
			NextUnit      *string
			NextTest      *string
			Status        string
		}

		// Load participants enrolled in this run, excluding staff and Demo-run enrollments
		// For Demo runs: exclude ALL enrollments (participants should not appear)
		var participants []ParticipantOverviewRow
		if run.Status != "demo" {
			rows, err := db.Query(`
				SELECT u.id, u.email, u.username, u.first_name, u.last_name, cu2.pace,
				       (SELECT COUNT(*) FROM course_run_enrollments cre2 
				        JOIN course_runs cr2 ON cr2.id = cre2.course_run_id
				        WHERE cre2.user_id = u.id AND cr2.course_id = ?
				        AND cr2.status != 'demo') AS course_runs_count
				FROM course_run_enrollments cre
				JOIN users u ON u.id = cre.user_id
				JOIN course_users cu2 ON cu2.user_id = u.id AND cu2.course_id = ?
				WHERE cre.course_run_id = ?
				AND u.is_staff = 0
				ORDER BY u.last_name, u.first_name`, course.ID, course.ID, runID)
			if err != nil {
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
			defer rows.Close()

			for rows.Next() {
				var p ParticipantOverviewRow
				if err := rows.Scan(&p.ID, &p.Email, &p.Username, &p.FirstName, &p.LastName, &p.Pace, &p.CourseRuns); err != nil {
					continue
				}
				p.TotalUnits = totalUnits

				// Total tests in the course
				db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id = ?`, course.ID).Scan(&p.TotalTests)

				// Count completed units
				db.QueryRow(`
					SELECT COUNT(*) FROM unit_progress up
					JOIN units u ON u.id = up.unit_id
					WHERE up.user_id = ? AND u.course_id = ? AND up.finished_at IS NOT NULL`,
					p.ID, course.ID).Scan(&p.UnitsDone)

				// Count passed tests (aggregated across ALL runs the participant is enrolled in,
				// excluding Demo runs)
				db.QueryRow(`
					SELECT COUNT(DISTINCT tr.test_id) FROM test_registrations tr
					JOIN test_results res ON res.test_registration_id = tr.id
					JOIN test_dates td ON td.id = tr.test_date_id
					JOIN course_runs cr ON cr.id = td.course_run_id
					WHERE tr.user_id = ? AND res.passed = 1
					AND cr.status != 'demo'`,
					p.ID).Scan(&p.TestsDone)

				// Count failed tests (aggregated across ALL runs, excluding Demo runs)
				// Only count as failed when the student attended AND was graded as fail
				db.QueryRow(`
					SELECT COUNT(DISTINCT tr.test_id) FROM test_registrations tr
					JOIN test_results res ON res.test_registration_id = tr.id
					JOIN test_dates td ON td.id = tr.test_date_id
					JOIN course_runs cr ON cr.id = td.course_run_id
					WHERE tr.user_id = ? AND res.attended = 1 AND res.passed = 0
					AND cr.status != 'demo'`,
					p.ID).Scan(&p.FailedTests)

				// Compute participant status
				pc := services.NewProgressCalculator(db, *course)
				status, _ := pc.ParticipantStatus(p.ID, p.Pace)
				p.Status = status

				// Next incomplete unit (lowest running number with no finished_at)
				var nextUnitTitle sql.NullString
				db.QueryRow(`
					SELECT u.title FROM units u
					LEFT JOIN unit_progress up ON up.unit_id = u.id AND up.user_id = ?
					WHERE u.course_id = ? AND (up.finished_at IS NULL OR up.id IS NULL)
					ORDER BY u.running_number ASC LIMIT 1`, p.ID, course.ID).Scan(&nextUnitTitle)
				if nextUnitTitle.Valid {
					p.NextUnit = &nextUnitTitle.String
				}

				// Next uncompleted test (lowest running number without a passing result)
				var nextTestTitle sql.NullString
				db.QueryRow(`
					SELECT t.title FROM tests t
					LEFT JOIN test_registrations tr ON tr.test_id = t.id AND tr.user_id = ?
					LEFT JOIN test_results res ON res.test_registration_id = tr.id
					WHERE t.course_id = ? AND (tr.id IS NULL OR res.passed IS NULL OR res.passed = 0)
					ORDER BY t.running_number ASC LIMIT 1`, p.ID, course.ID).Scan(&nextTestTitle)
				if nextTestTitle.Valid {
					p.NextTest = &nextTestTitle.String
				}

				participants = append(participants, p)
			}
		}

		// CSV export
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="participants_run_%d.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Username", "Email", "First Name", "Last Name", "Pace", "Units Done", "Total Units", "Tests Passed", "Tests Failed", "Next Unit", "Next Test", "Status"})
			for _, p := range participants {
				_ = p.Pace
				cw.Write([]string{
					p.Username, p.Email, p.FirstName, p.LastName, p.Pace,
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.TestsDone), strconv.Itoa(p.FailedTests),
					derefString(p.NextUnit), derefString(p.NextTest),
					p.Status,
				})
			}
			cw.Flush()
			return
		}

		tmpl.Render(w, "courses/course_run_overview.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":            run,
				"InstructorName": func() string { n := ""; if instructorName.Valid { n = instructorName.String }; return n }(),
				"Participants":   participants,
			},
		})
	}
}

func derefString(s *string) string {
	if s == nil {
		return ""
	}
	return *s
}

// CourseRunEnrollmentsHandler shows the enrollments page for a course run.
func CourseRunEnrollmentsHandler(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu, canChange := canChangeEnrollments(w, r, db, slug)
		if course == nil {
			return
		}
		// Require at least participant status to view the page
		if cu == nil && !user.IsStaff {
			http.Error(w, "forbidden", http.StatusForbidden)
			return
		}

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Load enrolled participants (course_users who are participants AND enrolled in this run)
		type EnrollmentParticipant struct {
			CourseUserID int64
			Username     string
			Email        string
			UserID       int64
		}
		var enrolled []EnrollmentParticipant
		rows, err := db.Query(`
			SELECT cu.id, u.username, u.email, u.id
			FROM course_run_enrollments cre
			JOIN course_users cu ON cu.user_id = cre.user_id AND cu.course_id = ?
			JOIN users u ON u.id = cu.user_id
			WHERE cre.course_run_id = ? AND cu.is_participant = 1
			ORDER BY u.username`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()
		for rows.Next() {
			var ep EnrollmentParticipant
			rows.Scan(&ep.CourseUserID, &ep.Username, &ep.Email, &ep.UserID)
			enrolled = append(enrolled, ep)
		}

		// Load all runs for this course (for move targets, excluding current run)
		var allRuns []models.CourseRun
		allRows, err := db.Query(`
			SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date,
			       cr.weeks, cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
			       cr.semester, cr.study_program, cr.course_level, cr.instructor_id, cr.status
			FROM course_runs cr
			WHERE cr.course_id = ? AND cr.id != ?
			ORDER BY cr.title ASC`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer allRows.Close()
		for allRows.Next() {
			var cr models.CourseRun
			var excludedJSON string
			var instructorID sql.NullInt64
			if err := allRows.Scan(
				&cr.ID, &cr.CourseID, &cr.Title, &cr.StartDate, &cr.EndDate,
				&cr.Weeks, &excludedJSON, &cr.TestDateCount, &cr.EnrollmentOpen,
				&cr.Semester, &cr.StudyProgram, &cr.CourseLevel, &instructorID, &cr.Status,
			); err != nil {
				continue
			}
			if instructorID.Valid {
				cr.InstructorID = &instructorID.Int64
			}
			allRuns = append(allRuns, cr)
		}

		// Load participants NOT enrolled in this run (for the enroll select)
		type AvailableParticipant struct {
			CourseUserID int64
			Username     string
			Email        string
		}
		var available []AvailableParticipant
		rows2, err := db.Query(`
			SELECT cu.id, u.username, u.email
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.is_participant = 1
			AND NOT EXISTS (
				SELECT 1 FROM course_run_enrollments cre2
				WHERE cre2.course_run_id = ? AND cre2.user_id = u.id
			)
			ORDER BY u.username`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows2.Close()
		for rows2.Next() {
			var ap AvailableParticipant
			rows2.Scan(&ap.CourseUserID, &ap.Username, &ap.Email)
			available = append(available, ap)
		}

		// Build a map of user_id -> set of run_ids they're enrolled in
		enrolledRunMap := make(map[int64]map[int64]bool)
		for _, ep := range enrolled {
			if _, ok := enrolledRunMap[ep.UserID]; !ok {
				enrolledRunMap[ep.UserID] = make(map[int64]bool)
			}
			enrolledRunMap[ep.UserID][runID] = true
		}
		// Also get enrollments from other runs for users enrolled in this run
		enrollRows, _ := db.Query(`
			SELECT cre.user_id, cre.course_run_id
			FROM course_run_enrollments cre
			WHERE cre.course_run_id IN (SELECT id FROM course_runs WHERE course_id = ?)
			AND cre.user_id IN (SELECT user_id FROM course_run_enrollments WHERE course_run_id = ?)`,
			course.ID, runID)
		if enrollRows != nil {
			defer enrollRows.Close()
			for enrollRows.Next() {
				var uid int64
				var rid int64
				enrollRows.Scan(&uid, &rid)
				if _, ok := enrolledRunMap[uid]; !ok {
					enrolledRunMap[uid] = make(map[int64]bool)
				}
				enrolledRunMap[uid][rid] = true
			}
		}

		// Build move targets for each enrolled participant
		type MoveTarget struct {
			UserID       int64
			CourseUserID int64
			TargetRuns   []models.CourseRun
		}
		var moveTargets map[int64][]models.CourseRun = make(map[int64][]models.CourseRun)
		for _, ep := range enrolled {
			userEnrolledRuns := enrolledRunMap[ep.UserID]
			var targets []models.CourseRun
			for _, candidateRun := range allRuns {
				if !userEnrolledRuns[candidateRun.ID] {
					targets = append(targets, candidateRun)
				}
			}
			if len(targets) > 0 {
				moveTargets[ep.UserID] = targets
			}
		}

		tmpl.Render(w, "courses/course_run_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":               run,
				"Enrolled":          enrolled,
				"Available":         available,
				"MoveTargets":       moveTargets,
				"CanChangeEnroll":   canChange,
			},
		})
	}
}

// EnrollInCourseRun enrolls a course participant in this specific run.
func EnrollInCourseRun(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, ok := requireEnrollmentChangePermission(w, r, db, slug, runID)
		if !ok {
			return
		}

		// Verify run belongs to this course
		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		courseUserIDStr := r.FormValue("course_user_id")
		courseUserID, err := strconv.ParseInt(courseUserIDStr, 10, 64)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid participant selected."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		// Verify the course_user belongs to this course and get their user_id
		var userID int64
		var username string
		err = db.QueryRow(`SELECT cu.user_id, u.username FROM course_users cu JOIN users u ON u.id = cu.user_id WHERE cu.id = ? AND cu.course_id = ?`,
			courseUserID, course.ID).Scan(&userID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		// Count existing enrollments for this user in course runs (for sequence)
		var seq int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ?`, userID).Scan(&seq)

		result, err := db.Exec(`
			INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id, sequence)
			VALUES (?, ?, ?)`, userID, runID, seq+1)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll participant."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}
		affected, err := result.RowsAffected()
		if err != nil || affected == 0 {
			SetFlash(w, FlashMessage{Type: "info", Message: fmt.Sprintf("%s is already enrolled in %s.", username, run.Title)})
		} else {
			SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, run.Title)})
		}
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
	}
}

// RemoveFromRun removes a participant from this course run.
func RemoveFromRun(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		courseUserIDStr := r.PathValue("courseUserID")
		courseUserID, _ := strconv.ParseInt(courseUserIDStr, 10, 64)

		course, ok := requireEnrollmentChangePermission(w, r, db, slug, runID)
		if !ok {
			return
		}

		// Verify run belongs to this course
		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Resolve the user from the course_user and verify enrollment
		var userID int64
		var username string
		err = db.QueryRow(`SELECT cu.user_id, u.username FROM course_users cu JOIN users u ON u.id = cu.user_id WHERE cu.id = ? AND cu.course_id = ?`,
			courseUserID, course.ID).Scan(&userID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		// Delete the enrollment (not the course_user record)
		result, err := db.Exec(`DELETE FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			userID, runID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not remove participant."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}
		affected, err := result.RowsAffected()
		if err != nil || affected == 0 {
			SetFlash(w, FlashMessage{Type: "info", Message: fmt.Sprintf("%s is not enrolled in %s.", username, run.Title)})
		} else {
			SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, run.Title)})
		}
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
	}
}

// MoveToAnotherRun moves a participant from the current run to another run.
func MoveToAnotherRun(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, ok := requireEnrollmentChangePermission(w, r, db, slug, runID)
		if !ok {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		courseUserIDStr := r.FormValue("course_user_id")
		courseUserID, err := strconv.ParseInt(courseUserIDStr, 10, 64)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid participant selected."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		targetRunIDStr := r.FormValue("target_run_id")
		targetRunID, err := strconv.ParseInt(targetRunIDStr, 10, 64)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid target run selected."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		// Verify source and target runs belong to this course
		sourceRun, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		targetRun, err := loadCourseRun(db, targetRunID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Resolve the user from the course_user and verify enrollment in source run
		var userID int64
		var username string
		err = db.QueryRow(`SELECT cu.user_id, u.username FROM course_users cu JOIN users u ON u.id = cu.user_id WHERE cu.id = ? AND cu.course_id = ?`,
			courseUserID, course.ID).Scan(&userID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		// Verify user is actually enrolled in the source run
		var enrollmentCount int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			userID, runID).Scan(&enrollmentCount)
		if enrollmentCount == 0 {
			SetFlash(w, FlashMessage{Type: "info", Message: fmt.Sprintf("%s is not enrolled in %s.", username, sourceRun.Title)})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		// Verify user is NOT enrolled in the target run
		var targetEnrollmentCount int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			userID, targetRunID).Scan(&targetEnrollmentCount)
		if targetEnrollmentCount > 0 {
			SetFlash(w, FlashMessage{Type: "info", Message: fmt.Sprintf("%s is already enrolled in %s.", username, targetRun.Title)})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
			return
		}

		// Move: delete enrollment from source run and add to target run
		db.Exec(`DELETE FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`, userID, runID)

		// Count existing enrollments for this user (for sequence)
		var seq int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ?`, userID).Scan(&seq)
		db.Exec(`INSERT INTO course_run_enrollments (user_id, course_run_id, sequence) VALUES (?, ?, ?)`,
			userID, targetRunID, seq+1)

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s to %s.", username, targetRun.Title)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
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
				"Run":        run,
				"TestDates":  testDates,
				"ActiveRuns": func() []models.CourseRun { ar, _ := getActiveAssignedRuns(db, slug, user.ID); return ar }(),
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
				"Run":        run,
				"Weeks":      weeks,
				"ActiveRuns": func() []models.CourseRun { ar, _ := getActiveAssignedRuns(db, slug, user.ID); return ar }(),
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
				"ActiveRuns":    func() []models.CourseRun { ar, _ := getActiveAssignedRuns(db, slug, user.ID); return ar }(),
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

// nextNotYetPassedTestID returns the ID of the lowest-numbered test for which
// the user has no recorded passing result, or 0 if all tests are passed.
func nextNotYetPassedTestID(db *sql.DB, courseID int64, userID int64) (int64, error) {
	var testID int64
	err := db.QueryRow(`
		SELECT t.id FROM tests t
		WHERE t.course_id = ?
		AND NOT EXISTS (
			SELECT 1 FROM test_registrations tr2
			JOIN test_results res2 ON res2.test_registration_id = tr2.id
			WHERE tr2.user_id = ? AND tr2.test_id = t.id
			AND res2.attended = 1 AND res2.passed = 1
		)
		ORDER BY t.running_number ASC LIMIT 1`, courseID, userID).Scan(&testID)
	return testID, err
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
			Reg                            models.TestRegistration
			User                           models.User
			Test                           models.Test
			Result                         *models.TestResult
			NextNotYetPassedTestID         int64  // 0 if all tests passed
			NextNotYetPassedTestTitle      string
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
			ORDER BY t.running_number, u.username ASC`, testDateID)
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
			// Get next not-yet-passed test for this participant
			nextTestID, _ := nextNotYetPassedTestID(db, course.ID, row.Reg.UserID)
			row.NextNotYetPassedTestID = nextTestID
			if nextTestID > 0 {
				var title string
				db.QueryRow(`SELECT title FROM tests WHERE id = ?`, nextTestID).Scan(&title)
				row.NextNotYetPassedTestTitle = title
			}
			registrations = append(registrations, row)
		}

		// Load all tests in the course (for change-test dropdowns and add-walk-in test select)
		var courseTests []models.Test
		testRows, _ := db.Query(`SELECT id, running_number, title FROM tests WHERE course_id = ? ORDER BY running_number ASC`, course.ID)
		if testRows != nil {
			for testRows.Next() {
				var t models.Test
				testRows.Scan(&t.ID, &t.RunningNumber, &t.Title)
				courseTests = append(courseTests, t)
			}
			testRows.Close()
		}

		// Build a set of (user_id, test_id) pairs already registered for this date
		type userTestPair struct {
			UserID int64
			TestID int64
		}
		registeredPairs := make(map[userTestPair]bool)
		for _, reg := range registrations {
			registeredPairs[userTestPair{reg.Reg.UserID, reg.Reg.TestID}] = true
		}

		// Load all course participants (for walk-in select - includes those with some registration already)
		type AvailableParticipant struct {
			ID            int64
			Username      string
			LastName      string
			FirstName     string
			Email         string
			NextTestID    int64
			NextTestTitle string
		}
		var availableParticipants []AvailableParticipant
		partRows, _ := db.Query(`
			SELECT u.id, u.username, u.last_name, u.first_name, u.email
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.is_participant = 1
			ORDER BY u.username ASC`, course.ID)
		if partRows != nil {
			for partRows.Next() {
				var p AvailableParticipant
				partRows.Scan(&p.ID, &p.Username, &p.LastName, &p.FirstName, &p.Email)
				nextTestID, _ := nextNotYetPassedTestID(db, course.ID, p.ID)
				p.NextTestID = nextTestID
				if nextTestID > 0 {
					var title string
					db.QueryRow(`SELECT title FROM tests WHERE id = ?`, nextTestID).Scan(&title)
					p.NextTestTitle = title
				}
				availableParticipants = append(availableParticipants, p)
			}
			partRows.Close()
		}

		tmpl.Render(w, "courses/record_test_results.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"TestDate":              td,
				"Registrations":         registrations,
				"Tests":                 courseTests,
				"AvailableParticipants": availableParticipants,
				"RegisteredPairs":       registeredPairs,
				"ActiveRuns":            func() []models.CourseRun { ar, _ := getActiveAssignedRuns(db, slug, user.ID); return ar }(),
			},
		})
	}
}


// RecordTestResultsPost saves test results. Only updates fields the instructor entered.
// Leaving score or pass/fail unset does not clear existing values.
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

		// Validate all percentages before writing anything.
		type resultUpdate struct {
			hasPercentage bool
			percentage    *float64
			hasPassed     bool
			passed        *bool
		}
		updates := make(map[int64]resultUpdate, len(regIDs))
		for _, regID := range regIDs {
			key := strconv.FormatInt(regID, 10)
			pctStr := strings.TrimSpace(r.FormValue("percentage_" + key))
			upd := resultUpdate{}
			if pctStr != "" {
				val, err := strconv.ParseFloat(pctStr, 64)
				if err != nil {
					SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%q is not a valid percentage. Enter a number between 0 and 100. Nothing was saved.", pctStr)})
					http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
					return
				}
				if val < 0 || val > 100 {
					SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("Invalid score: %s is not between 0 and 100. Scores must be a percentage between 0 and 100. Nothing was saved.", pctStr)})
					http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
					return
				}
				upd.hasPercentage = true
				v := val
				upd.percentage = &v
			}

			passedStr := r.FormValue("passed_" + key)
			if passedStr == "1" {
				t := true
				upd.passed = &t
				upd.hasPassed = true
			} else if passedStr == "0" {
				f := false
				upd.passed = &f
				upd.hasPassed = true
			}
			updates[regID] = upd
		}

		for _, regID := range regIDs {
			key := strconv.FormatInt(regID, 10)
			attended := r.FormValue("attended_"+key) == "1"
			notes := r.FormValue("notes_"+key)
			upd := updates[regID]

			// If percentage not provided in form, preserve existing value
			var pctVal interface{} // nil means NULL (insert as NULL or keep existing)
			if upd.hasPercentage {
				v := *upd.percentage
				pctVal = &v
			} else {
				var existing sql.NullFloat64
				err2 := db.QueryRow(`SELECT percentage FROM test_results WHERE test_registration_id = ?`, regID).Scan(&existing)
				if err2 == nil && existing.Valid {
					pctVal = &existing.Float64
				} else {
					pctVal = (*float64)(nil) // NULL for new registrations
				}
			}

			// If passed not provided in form, preserve existing value
			var passVal interface{} // nil means NULL or keep existing
			if upd.hasPassed {
				v := *upd.passed
				passVal = &v
			} else {
				var existing sql.NullInt64
				err2 := db.QueryRow(`SELECT passed FROM test_results WHERE test_registration_id = ?`, regID).Scan(&existing)
				if err2 == nil && existing.Valid {
					b := existing.Int64 == 1
					passVal = &b
				} else {
					passVal = (*bool)(nil) // NULL for new registrations
				}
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
				regID, boolToInt(attended), pctVal, passVal, notes, user.ID)
			if err != nil {
				// Log but continue
				_ = err
			}
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Results saved."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
	}
}


// AddWalkIn registers a participant who showed up but wasn't registered.
func AddWalkIn(db *sql.DB) http.HandlerFunc {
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
		testIDStr := strings.TrimSpace(r.FormValue("test_id"))

		userID, err := strconv.ParseInt(userIDStr, 10, 64)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid participant selected."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
			return
		}

		var testID int64
		if testIDStr != "" {
			testID, err = strconv.ParseInt(testIDStr, 10, 64)
			if err != nil || testID == 0 {
				SetFlash(w, FlashMessage{Type: "error", Message: "Invalid test selected."})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
				return
			}
		} else {
			// No test chosen - default to next not-yet-passed test
			testID, err = nextNotYetPassedTestID(db, course.ID, userID)
			if err != nil || testID == 0 {
				var username string
				db.QueryRow(`SELECT u.username FROM users u WHERE u.id = ?`, userID).Scan(&username)
				SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("No next not-yet-passed test found for %s. Please choose a test.", username)})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
				return
			}
		}

		// Verify user is a participant of this course
		var cuID int64
		err = db.QueryRow(`SELECT id FROM course_users WHERE user_id = ? AND course_id = ? AND is_participant = 1`, userID, course.ID).Scan(&cuID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found in course."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
			return
		}

		// Check if already registered for this test on this date (duplicate check)
		var existingCount int
		db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ? AND user_id = ? AND test_id = ?`,
			testDateID, userID, testID).Scan(&existingCount)
		if existingCount > 0 {
			var username string
			var testTitle string
			db.QueryRow(`SELECT u.username FROM users u WHERE u.id = ?`, userID).Scan(&username)
			db.QueryRow(`SELECT title FROM tests WHERE id = ?`, testID).Scan(&testTitle)
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already registered for %s on this date.", username, testTitle)})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
			return
		}

		// Create the registration (no result yet recorded - score/pass-fail/attendance all unset)
		_, err = db.Exec(`INSERT INTO test_registrations (user_id, test_id, test_date_id) VALUES (?, ?, ?)`,
			userID, testID, testDateID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not register participant."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
			return
		}

		// Success message
		var username string
		var testTitle string
		db.QueryRow(`SELECT u.username FROM users u WHERE u.id = ?`, userID).Scan(&username)
		db.QueryRow(`SELECT title FROM tests WHERE id = ?`, testID).Scan(&testTitle)
		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Registered %s for %s.", username, testTitle)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
	}
}

// ChangeRegistrationTest changes which test a registration is for, on the same date.
func ChangeRegistrationTest(db *sql.DB) http.HandlerFunc {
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
		newTestIDStr := strings.TrimSpace(r.FormValue("new_test_id"))

		regID, err := strconv.ParseInt(regIDStr, 10, 64)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid registration selected."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
			return
		}

		if newTestIDStr == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "Please select a test."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
			return
		}

		newTestID, err := strconv.ParseInt(newTestIDStr, 10, 64)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid test selected."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
			return
		}

		// Verify registration exists and is for this test date
		var regTestID int64
		var userID int64
		err = db.QueryRow(`SELECT test_id, user_id FROM test_registrations WHERE id = ? AND test_date_id = ?`, regID, testDateID).Scan(&regTestID, &userID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Registration not found for this date."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
			return
		}

		// Check if already registered for the new test on this date (duplicate check)
		var existingCount int
		db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ? AND user_id = ? AND test_id = ?`,
			testDateID, userID, newTestID).Scan(&existingCount)
		if existingCount > 0 {
			var username string
			var testTitle string
			db.QueryRow(`SELECT u.username FROM users u WHERE u.id = ?`, userID).Scan(&username)
			db.QueryRow(`SELECT title FROM tests WHERE id = ?`, newTestID).Scan(&testTitle)
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already registered for %s on this date.", username, testTitle)})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
			return
		}

		// Update the registration's test_id (keeps all other data intact including result)
		_, err = db.Exec(`UPDATE test_registrations SET test_id = ? WHERE id = ?`, newTestID, regID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not update registration."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
			return
		}

		// Success message
		var username string
		var testTitle string
		db.QueryRow(`SELECT u.username FROM users u WHERE u.id = ?`, userID).Scan(&username)
		db.QueryRow(`SELECT title FROM tests WHERE id = ?`, newTestID).Scan(&testTitle)
		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s to %s.", username, testTitle)})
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
