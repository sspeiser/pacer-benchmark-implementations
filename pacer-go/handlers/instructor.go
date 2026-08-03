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

// semesterFormat matches a well-formed semester: a four-digit year, a hyphen,
// then SS (summer) or WS (winter), e.g. 2026-WS.
var semesterFormat = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

// canManageCourse reports whether the user may create or edit a course run and
// enroll, move or remove participants: any instructor of the course, or any
// staff user.
func canManageCourse(user *models.User, cu *models.CourseUser) bool {
	return user.IsStaff || (cu != nil && cu.IsInstructor)
}

// requireInstructor checks that the current user may manage the course — an
// instructor of the course, or a staff user. Returns course and courseUser
// (courseUser may be nil for a staff user with no course role) or writes an
// error and returns nil, nil.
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

// requireCourseAccess loads the course and the user's role, admitting anyone
// with a stake in the course: a participant, an instructor, or a staff user.
// It returns the course, the user's course role (may be nil for a staff user
// with no course role) and whether that user may manage the course (instructor
// or staff). On a missing course or a user with no access it writes the
// response and returns a nil course.
func requireCourseAccess(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser, bool) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil, false
	}
	if !user.IsStaff && (cu == nil || (!cu.IsParticipant && !cu.IsInstructor)) {
		http.Error(w, "forbidden", http.StatusForbidden)
		return nil, nil, false
	}
	return course, cu, canManageCourse(user, cu)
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

// ManageCourseRuns shows the course-run list: every run of the course in one
// sortable table, narrowed by an optional status filter and scope.
func ManageCourseRuns(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Filters default to showing every run of the course.
		statusFilter := r.URL.Query().Get("status")
		if statusFilter == "" {
			statusFilter = "all"
		}
		scope := r.URL.Query().Get("scope")
		if scope == "" {
			scope = "all"
		}

		query := `
			SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date, cr.weeks, cr.excluded_weeks,
			       cr.test_date_count, cr.enrollment_open, cr.semester, cr.study_program, cr.course_level,
			       cr.instructor_id, cr.status, COALESCE(u.username, '')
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
		// Sort: semester descending (newest first), then study program then course
		// level ascending. Runs with no semester (Needs review) sort last.
		query += `
			ORDER BY (cr.semester IS NULL OR cr.semester = '') ASC,
			         cr.semester DESC, cr.study_program ASC, cr.course_level ASC`

		rows, err := db.Query(query, args...)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type RunItem struct {
			Run             models.CourseRun
			EnrollmentCount int
			TestDateCount   int
		}
		var runItems []RunItem
		for rows.Next() {
			var item RunItem
			var excludedJSON string
			var instrID sql.NullInt64
			if err := rows.Scan(
				&item.Run.ID, &item.Run.CourseID, &item.Run.Title, &item.Run.StartDate, &item.Run.EndDate,
				&item.Run.Weeks, &excludedJSON, &item.Run.TestDateCount, &item.Run.EnrollmentOpen,
				&item.Run.Semester, &item.Run.StudyProgram, &item.Run.CourseLevel,
				&instrID, &item.Run.Status, &item.Run.InstructorName,
			); err != nil {
				continue
			}
			json.Unmarshal([]byte(excludedJSON), &item.Run.ExcludedWeeks)
			if instrID.Valid {
				id := instrID.Int64
				item.Run.InstructorID = &id
			}
			// The Enrolled count reflects progression figures: staff-role users and
			// enrollments made in a Demo run do not contribute.
			db.QueryRow(`
				SELECT COUNT(*) FROM course_run_enrollments cre
				JOIN users u ON u.id = cre.user_id
				JOIN course_runs cr ON cr.id = cre.course_run_id
				WHERE cre.course_run_id = ? AND u.is_staff = 0 AND cr.status != 'demo'`,
				item.Run.ID).Scan(&item.EnrollmentCount)
			db.QueryRow(`SELECT COUNT(*) FROM test_dates WHERE course_run_id = ?`, item.Run.ID).Scan(&item.TestDateCount)
			runItems = append(runItems, item)
		}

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

// loadCourseRun loads a single run (with its instructor's username) scoped to a
// course, returning sql.ErrNoRows if it does not belong to the course.
func loadCourseRun(db *sql.DB, runID, courseID int64) (*models.CourseRun, error) {
	var run models.CourseRun
	var excludedJSON string
	var instrID sql.NullInt64
	var instrName sql.NullString
	err := db.QueryRow(`
		SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date, cr.weeks, cr.excluded_weeks,
		       cr.test_date_count, cr.enrollment_open, cr.semester, cr.study_program, cr.course_level,
		       cr.instructor_id, cr.status, COALESCE(u.username, '')
		FROM course_runs cr
		LEFT JOIN users u ON u.id = cr.instructor_id
		WHERE cr.id = ? AND cr.course_id = ?`, runID, courseID).Scan(
		&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.EndDate, &run.Weeks, &excludedJSON,
		&run.TestDateCount, &run.EnrollmentOpen, &run.Semester, &run.StudyProgram, &run.CourseLevel,
		&instrID, &run.Status, &instrName,
	)
	if err != nil {
		return nil, err
	}
	json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
	if instrID.Valid {
		id := instrID.Int64
		run.InstructorID = &id
	}
	run.InstructorName = instrName.String
	return &run, nil
}

// instructorCandidate is one option for a run's assigned instructor.
type instructorCandidate struct {
	ID       int64
	Username string
}

// loadInstructorCandidates returns every staff user together with every
// instructor of the course, plus the currently assigned instructor (if any) so
// it is always among the options.
func loadInstructorCandidates(db *sql.DB, courseID int64, assigned *int64) []instructorCandidate {
	var assignedID int64
	if assigned != nil {
		assignedID = *assigned
	}
	rows, err := db.Query(`
		SELECT DISTINCT u.id, u.username
		FROM users u
		WHERE u.is_staff = 1
		   OR u.id IN (SELECT user_id FROM course_users WHERE course_id = ? AND is_instructor = 1)
		   OR u.id = ?
		ORDER BY u.username`, courseID, assignedID)
	if err != nil {
		return nil
	}
	defer rows.Close()
	var candidates []instructorCandidate
	for rows.Next() {
		var c instructorCandidate
		if err := rows.Scan(&c.ID, &c.Username); err == nil {
			candidates = append(candidates, c)
		}
	}
	return candidates
}

// applyRunForm reads the create/edit form into run and validates it, returning
// a user-facing error message (empty on success). It does not touch run.ID or
// run.CourseID.
func applyRunForm(r *http.Request, run *models.CourseRun) string {
	run.Title = strings.TrimSpace(r.FormValue("title"))
	run.Semester = strings.TrimSpace(r.FormValue("semester"))
	run.StudyProgram = r.FormValue("study_program")
	run.CourseLevel = r.FormValue("course_level")
	run.StartDate = strings.TrimSpace(r.FormValue("start_date"))
	run.EndDate = strings.TrimSpace(r.FormValue("end_date"))

	switch r.FormValue("status") {
	case "completed":
		run.Status = "completed"
	case "demo":
		run.Status = "demo"
	default:
		run.Status = "active"
	}

	if instr := strings.TrimSpace(r.FormValue("instructor")); instr != "" {
		if id, err := strconv.ParseInt(instr, 10, 64); err == nil {
			run.InstructorID = &id
		}
	} else {
		run.InstructorID = nil
	}

	weeks, _ := strconv.Atoi(r.FormValue("weeks"))
	if weeks <= 0 {
		weeks = 12
	}
	run.Weeks = weeks

	tdc, _ := strconv.Atoi(r.FormValue("test_date_count"))
	if tdc <= 0 {
		tdc = 6
	}
	run.TestDateCount = tdc

	var excluded models.ExcludedWeeks
	for _, part := range splitComma(r.FormValue("excluded_weeks")) {
		if n, err := strconv.Atoi(part); err == nil {
			excluded = append(excluded, n)
		}
	}
	run.ExcludedWeeks = excluded

	// A Demo run is exempt from the semester format rule. For every other status
	// a semester that is present must be well-formed; an absent semester leaves
	// the run flagged as Needs review rather than being rejected.
	if run.Status != "demo" && run.Semester != "" && !semesterFormat.MatchString(run.Semester) {
		return "Semester must look like 2026-WS or 2026-SS."
	}
	return ""
}

// renderRunForm renders the shared create/edit form.
func renderRunForm(tmpl TemplateRenderer, w http.ResponseWriter, user *models.User, course *models.Course, cu *models.CourseUser, run models.CourseRun, candidates []instructorCandidate, isEdit bool, errMsg string) {
	action := "/courses/" + course.Slug + "/instructor/courseruns/new/"
	heading := "Create course run"
	if isEdit {
		action = fmt.Sprintf("/courses/%s/instructor/courseruns/%d/edit/", course.Slug, run.ID)
		heading = "Edit course run"
	}
	var selectedInstructor int64
	if run.InstructorID != nil {
		selectedInstructor = *run.InstructorID
	}
	excludedParts := make([]string, 0, len(run.ExcludedWeeks))
	for _, wk := range run.ExcludedWeeks {
		excludedParts = append(excludedParts, strconv.Itoa(wk))
	}
	tmpl.Render(w, "courses/course_run_form.html", PageData{
		User:       user,
		Course:     course,
		CourseUser: cu,
		ActiveTab:  "instructor",
		Data: map[string]any{
			"Run":                run,
			"Candidates":         candidates,
			"IsEdit":             isEdit,
			"FormAction":         action,
			"Heading":            heading,
			"Error":              errMsg,
			"SelectedInstructor": selectedInstructor,
			"ExcludedWeeksStr":   strings.Join(excludedParts, ","),
		},
	})
}

// CourseRunNewForm shows the create-course-run form.
func CourseRunNewForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run := models.CourseRun{CourseID: course.ID, Status: "active", Weeks: 12, TestDateCount: 6}
		candidates := loadInstructorCandidates(db, course.ID, nil)
		renderRunForm(tmpl, w, user, course, cu, run, candidates, false, "")
	}
}

// CourseRunCreate persists a new course run.
func CourseRunCreate(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		run := models.CourseRun{CourseID: course.ID}
		if errMsg := applyRunForm(r, &run); errMsg != "" {
			candidates := loadInstructorCandidates(db, course.ID, run.InstructorID)
			renderRunForm(tmpl, w, user, course, cu, run, candidates, false, errMsg)
			return
		}

		excludedJSON, _ := json.Marshal(run.ExcludedWeeks)
		_, err := db.Exec(`
			INSERT INTO course_runs
				(course_id, title, start_date, end_date, weeks, excluded_weeks, test_date_count,
				 enrollment_open, semester, study_program, course_level, instructor_id, status)
			VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)`,
			course.ID, run.Title, run.StartDate, run.EndDate, run.Weeks, string(excludedJSON),
			run.TestDateCount, run.Semester, run.StudyProgram, run.CourseLevel, run.InstructorID, run.Status)
		if err != nil {
			candidates := loadInstructorCandidates(db, course.ID, run.InstructorID)
			renderRunForm(tmpl, w, user, course, cu, run, candidates, false, "Could not create course run.")
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusSeeOther)
	}
}

// CourseRunEditForm shows the edit-course-run form.
func CourseRunEditForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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
		candidates := loadInstructorCandidates(db, course.ID, run.InstructorID)
		renderRunForm(tmpl, w, user, course, cu, *run, candidates, true, "")
	}
}

// CourseRunUpdate persists edits to a course run.
func CourseRunUpdate(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		if errMsg := applyRunForm(r, run); errMsg != "" {
			candidates := loadInstructorCandidates(db, course.ID, run.InstructorID)
			renderRunForm(tmpl, w, user, course, cu, *run, candidates, true, errMsg)
			return
		}

		excludedJSON, _ := json.Marshal(run.ExcludedWeeks)
		_, err = db.Exec(`
			UPDATE course_runs SET
				title = ?, start_date = ?, end_date = ?, weeks = ?, excluded_weeks = ?,
				test_date_count = ?, semester = ?, study_program = ?, course_level = ?,
				instructor_id = ?, status = ?
			WHERE id = ? AND course_id = ?`,
			run.Title, run.StartDate, run.EndDate, run.Weeks, string(excludedJSON),
			run.TestDateCount, run.Semester, run.StudyProgram, run.CourseLevel,
			run.InstructorID, run.Status, run.ID, course.ID)
		if err != nil {
			candidates := loadInstructorCandidates(db, course.ID, run.InstructorID)
			renderRunForm(tmpl, w, user, course, cu, *run, candidates, true, "Could not update course run.")
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusSeeOther)
	}
}

// CourseRunTestDates shows a run's test-dates page: the run's test dates with
// per-date actions (record results, export CSV) and the generation form.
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
		var testDates []TestDateItem
		tdRows, _ := db.Query(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, runID)
		if tdRows != nil {
			for tdRows.Next() {
				var td TestDateItem
				tdRows.Scan(&td.TestDate.ID, &td.TestDate.CourseRunID, &td.TestDate.ScheduledAt, &td.TestDate.RegistrationDeadline)
				db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ?`, td.TestDate.ID).Scan(&td.RegistrationCount)
				testDates = append(testDates, td)
			}
			tdRows.Close()
		}

		tmpl.Render(w, "courses/course_run_test_dates.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":       *run,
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


// loadMenuRuns returns the Active runs the given user is the assigned
// instructor of, for the instructor menu's per-run entries.
func loadMenuRuns(db *sql.DB, courseID, userID int64) []models.CourseRun {
	rows, err := db.Query(`
		SELECT id, title FROM course_runs
		WHERE course_id = ? AND instructor_id = ? AND status = 'active'
		ORDER BY title ASC, id ASC`, courseID, userID)
	if err != nil {
		return nil
	}
	defer rows.Close()
	var runs []models.CourseRun
	for rows.Next() {
		var run models.CourseRun
		if err := rows.Scan(&run.ID, &run.Title); err == nil {
			runs = append(runs, run)
		}
	}
	return runs
}

// participantStatusDisplay maps a RAG status to the overview's exact badge
// text and CSS class.
func participantStatusDisplay(status string) (text, class string) {
	switch status {
	case services.ParticipantRed:
		return "At risk", "status-red"
	case services.ParticipantYellow:
		return "Behind", "status-yellow"
	default:
		return "On track", "status-green"
	}
}

// runParticipantRow is one row of a run's overview participant table.
type runParticipantRow struct {
	User        models.User
	Pace        string
	CourseRuns  int
	UnitsDone   int
	TotalUnits  int
	TestsDone   int
	TotalTests  int
	// TotalFailures is the participant's total number of failed sittings across
	// all of the course's tests and all of their (non-Demo) runs.
	TotalFailures int
	// OpenFailures is the number of failed sittings of the participant's next
	// test; HasNextTest is false when they have passed every test.
	OpenFailures int
	HasNextTest  bool
	NextTestID   int64
	// DaysSinceAttended is the whole-day count since the most recent test the
	// participant attended; HasAttended is false when they never attended one.
	DaysSinceAttended int
	HasAttended       bool
	// RegisteredAhead is true when at least one registration is for an upcoming
	// date.
	RegisteredAhead bool
	StatusText      string
	StatusClass     string
}

// nextTestSummaryRow is one row of the run overview's next-test summary: a course
// test with how many of this run's participants have it up next and how many of
// those are on a second-or-later try.
type nextTestSummaryRow struct {
	Test      models.Test
	UpNext    int
	SecondTry int
}

// participantSittingMetrics gathers a participant's whole-history sitting figures
// for one course: total failed sittings, failed sittings per test, the most
// recent attended test date, and whether any registration is for an upcoming
// date. It counts every sitting across all of the course's non-Demo runs, not
// only the most recent per test. A failed sitting is one the participant attended
// and was graded as failing.
func participantSittingMetrics(db *sql.DB, courseID, userID int64, now time.Time) (totalFailures int, failuresByTest map[int64]int, passedTests map[int64]bool, lastAttended *time.Time, registeredAhead bool) {
	failuresByTest = make(map[int64]int)
	passedTests = make(map[int64]bool)
	rows, err := db.Query(`
		SELECT tr.test_id, td.scheduled_at, tres.attended, tres.passed
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		JOIN test_dates td ON td.id = tr.test_date_id
		JOIN course_runs cr ON cr.id = td.course_run_id
		LEFT JOIN test_results tres ON tres.test_registration_id = tr.id
		WHERE tr.user_id = ? AND t.course_id = ? AND cr.status != 'demo'`,
		userID, courseID)
	if err != nil {
		return
	}
	defer rows.Close()
	for rows.Next() {
		var testID int64
		var scheduledAt time.Time
		var attended, passed sql.NullBool
		if err := rows.Scan(&testID, &scheduledAt, &attended, &passed); err != nil {
			continue
		}
		if scheduledAt.After(now) {
			registeredAhead = true
		}
		if attended.Valid && attended.Bool {
			if lastAttended == nil || scheduledAt.After(*lastAttended) {
				t := scheduledAt
				lastAttended = &t
			}
			if passed.Valid {
				if passed.Bool {
					passedTests[testID] = true
				} else {
					totalFailures++
					failuresByTest[testID]++
				}
			}
		}
	}
	return
}

// CourseRunOverview shows one run's own participant overview: exactly the
// participants enrolled in that run, with their per-participant figures.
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

		now := time.Now()
		pc := services.NewProgressCalculator(db, *course)
		var participants []runParticipantRow
		for rows.Next() {
			var p runParticipantRow
			if err := rows.Scan(&p.User.ID, &p.User.Email, &p.User.Username,
				&p.User.FirstName, &p.User.LastName, &p.Pace); err != nil {
				continue
			}

			// Course runs count: the number of (non-Demo) runs of this course the
			// participant is enrolled in. Reads the same on every run's overview.
			db.QueryRow(`
				SELECT COUNT(*) FROM course_run_enrollments cre
				JOIN course_runs cr ON cr.id = cre.course_run_id
				WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'demo'`,
				p.User.ID, course.ID).Scan(&p.CourseRuns)

			units, _ := pc.ComputeUnitsWithStatus(p.User.ID, p.Pace)
			p.TotalUnits = len(units)
			for _, u := range units {
				if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
					p.UnitsDone++
				}
			}

			// Whole-history sitting figures, drawn from every recorded sitting (not
			// only the most recent per test).
			totalFailures, failuresByTest, passedTests, lastAttended, registeredAhead := participantSittingMetrics(db, course.ID, p.User.ID, now)
			p.TotalFailures = totalFailures
			p.RegisteredAhead = registeredAhead
			if lastAttended != nil {
				p.HasAttended = true
				p.DaysSinceAttended = int(now.Sub(*lastAttended).Hours() / 24)
			}

			// Tests passed (most-recent-registration status, as elsewhere) drives the
			// tests-done figure. The next test is the lowest-numbered test with no
			// recorded passing result across the participant's whole history.
			tests, _ := pc.ComputeTestsWithStatus(p.User.ID, p.Pace)
			p.TotalTests = len(tests)
			for i := range tests {
				t := tests[i]
				if t.Status == services.StatusPassedOnTime || t.Status == services.StatusPassedLate {
					p.TestsDone++
				}
				if !p.HasNextTest && !passedTests[t.Test.ID] {
					p.HasNextTest = true
					p.NextTestID = t.Test.ID
				}
			}
			if p.HasNextTest {
				p.OpenFailures = failuresByTest[p.NextTestID]
			}

			status, _ := pc.ParticipantStatus(p.User.ID, p.Pace)
			p.StatusText, p.StatusClass = participantStatusDisplay(status)
			participants = append(participants, p)
		}

		// Next-test summary: for each test of the course, how many of this run's
		// participants have it up next and how many of those have failed it before.
		var summary []nextTestSummaryRow
		trows, _ := db.Query(`
			SELECT id, course_id, running_number, title, description, after_unit_id
			FROM tests WHERE course_id = ? ORDER BY running_number ASC`, course.ID)
		if trows != nil {
			for trows.Next() {
				var t models.Test
				if err := trows.Scan(&t.ID, &t.CourseID, &t.RunningNumber, &t.Title, &t.Description, &t.AfterUnitID); err != nil {
					continue
				}
				row := nextTestSummaryRow{Test: t}
				for i := range participants {
					if participants[i].HasNextTest && participants[i].NextTestID == t.ID {
						row.UpNext++
						if participants[i].OpenFailures > 0 {
							row.SecondTry++
						}
					}
				}
				summary = append(summary, row)
			}
			trows.Close()
		}

		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="courserun_%d_participants.csv"`, run.ID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Username", "Email", "Units Done", "Total Units", "Tests Done", "Total Tests", "Test failures", "Open failures", "Days since last attended", "Registered ahead", "Status"})
			for _, p := range participants {
				openFailures := ""
				if p.HasNextTest {
					openFailures = strconv.Itoa(p.OpenFailures)
				}
				days := ""
				if p.HasAttended {
					days = strconv.Itoa(p.DaysSinceAttended)
				}
				ahead := ""
				if p.RegisteredAhead {
					ahead = "yes"
				}
				cw.Write([]string{
					p.User.Username, p.User.Email,
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.TestsDone), strconv.Itoa(p.TotalTests),
					strconv.Itoa(p.TotalFailures), openFailures, days, ahead, p.StatusText,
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
				"Run":          *run,
				"Participants": participants,
				"TestSummary":  summary,
			},
		})
	}
}

// CourseRunStudentDetail shows a read-only, whole-history detail page for one
// student in the course. It gathers the same headline figures the run overview
// shows for the student, the (non-Demo) runs they are enrolled in, their
// finished and in-progress units, and their complete test history — one entry
// per registration, with the recorded result where one exists. It changes
// nothing.
func CourseRunStudentDetail(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		targetUserID, _ := strconv.ParseInt(r.PathValue("uid"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// The student, with their pace. The page only makes sense for someone with
		// a history in the course, so require a participant role or a run
		// enrollment here; otherwise it is not their page.
		var student models.User
		var pace string
		err := db.QueryRow(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name,
			       COALESCE(cu2.pace, 'normal')
			FROM users u
			LEFT JOIN course_users cu2 ON cu2.user_id = u.id AND cu2.course_id = ?
			WHERE u.id = ?`, course.ID, targetUserID).Scan(
			&student.ID, &student.Email, &student.Username,
			&student.FirstName, &student.LastName, &pace)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		var belongs int
		db.QueryRow(`
			SELECT COUNT(*) FROM course_users
			WHERE user_id = ? AND course_id = ? AND is_participant = 1`,
			targetUserID, course.ID).Scan(&belongs)
		if belongs == 0 {
			db.QueryRow(`
				SELECT COUNT(*) FROM course_run_enrollments cre
				JOIN course_runs cr ON cr.id = cre.course_run_id
				WHERE cre.user_id = ? AND cr.course_id = ?`,
				targetUserID, course.ID).Scan(&belongs)
		}
		if belongs == 0 {
			http.NotFound(w, r)
			return
		}

		now := time.Now()
		pc := services.NewProgressCalculator(db, *course)

		// Headline statistics — computed exactly as the run overview computes them.
		var courseRuns int
		db.QueryRow(`
			SELECT COUNT(*) FROM course_run_enrollments cre
			JOIN course_runs cr ON cr.id = cre.course_run_id
			WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'demo'`,
			targetUserID, course.ID).Scan(&courseRuns)

		units, _ := pc.ComputeUnitsWithStatus(targetUserID, pace)
		totalUnits := len(units)
		unitsDone := 0
		for _, u := range units {
			if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
				unitsDone++
			}
		}

		totalFailures, failuresByTest, passedTests, lastAttended, registeredAhead := participantSittingMetrics(db, course.ID, targetUserID, now)

		tests, _ := pc.ComputeTestsWithStatus(targetUserID, pace)
		totalTests := len(tests)
		testsDone := 0
		hasNextTest := false
		var nextTest models.Test
		var nextTestID int64
		for i := range tests {
			t := tests[i]
			if t.Status == services.StatusPassedOnTime || t.Status == services.StatusPassedLate {
				testsDone++
			}
			if !hasNextTest && !passedTests[t.Test.ID] {
				hasNextTest = true
				nextTest = t.Test
				nextTestID = t.Test.ID
			}
		}
		openFailures := 0
		if hasNextTest {
			openFailures = failuresByTest[nextTestID]
		}

		hasAttended := lastAttended != nil
		daysSinceAttended := 0
		if hasAttended {
			daysSinceAttended = int(now.Sub(*lastAttended).Hours() / 24)
		}

		status, _ := pc.ParticipantStatus(targetUserID, pace)
		statusText, statusClass := participantStatusDisplay(status)

		// Course runs the student is enrolled in (excluding Demo, consistent with
		// the runs-count figure), each with its dates, status and their sequence.
		type studentRun struct {
			Run      models.CourseRun
			Sequence int
		}
		var studentRuns []studentRun
		rrows, _ := db.Query(`
			SELECT cr.title, cr.start_date, cr.end_date, cr.status, cre.sequence
			FROM course_run_enrollments cre
			JOIN course_runs cr ON cr.id = cre.course_run_id
			WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'demo'
			ORDER BY cre.sequence ASC`, targetUserID, course.ID)
		if rrows != nil {
			for rrows.Next() {
				var sr studentRun
				if err := rrows.Scan(&sr.Run.Title, &sr.Run.StartDate, &sr.Run.EndDate, &sr.Run.Status, &sr.Sequence); err == nil {
					studentRuns = append(studentRuns, sr)
				}
			}
			rrows.Close()
		}

		// Units the student has finished (with finish date) or is in progress on
		// (started but not finished). Units they have not started are not listed.
		type unitRow struct {
			Number     int
			Title      string
			Finished   bool
			FinishedAt *time.Time
		}
		var unitRows []unitRow
		for _, u := range units {
			if u.Progress == nil {
				continue
			}
			if u.Progress.FinishedAt != nil {
				unitRows = append(unitRows, unitRow{u.Unit.RunningNumber, u.Unit.Title, true, u.Progress.FinishedAt})
			} else if u.Progress.StartedAt != nil {
				unitRows = append(unitRows, unitRow{u.Unit.RunningNumber, u.Unit.Title, false, nil})
			}
		}

		// Full test history: one row per registration across the student's whole
		// (non-Demo) history, with the recorded result where one exists.
		type sittingRow struct {
			TestNumber int
			TestTitle  string
			TestDate   time.Time
			HasResult  bool
			Attended   bool
			HasScore   bool
			Score      float64
			HasPassed  bool
			Passed     bool
			Note       string
		}
		var sittings []sittingRow
		srows, _ := db.Query(`
			SELECT t.running_number, t.title, td.scheduled_at,
			       res.id, res.attended, res.score_percentage, res.passed, res.notes
			FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			JOIN test_dates td ON td.id = tr.test_date_id
			JOIN course_runs cr ON cr.id = td.course_run_id
			LEFT JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.user_id = ? AND t.course_id = ? AND cr.status != 'demo'
			ORDER BY td.scheduled_at ASC, t.running_number ASC`,
			targetUserID, course.ID)
		if srows != nil {
			for srows.Next() {
				var row sittingRow
				var resID, attended, passed sql.NullInt64
				var score sql.NullFloat64
				var notes sql.NullString
				if err := srows.Scan(&row.TestNumber, &row.TestTitle, &row.TestDate,
					&resID, &attended, &score, &passed, &notes); err != nil {
					continue
				}
				if resID.Valid {
					row.HasResult = true
					row.Attended = attended.Valid && attended.Int64 == 1
					if score.Valid {
						row.HasScore = true
						row.Score = score.Float64
					}
					if passed.Valid {
						row.HasPassed = true
						row.Passed = passed.Int64 == 1
					}
					row.Note = notes.String
				}
				sittings = append(sittings, row)
			}
			srows.Close()
		}

		tmpl.Render(w, "courses/student_detail.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Student":           student,
				"Pace":              pace,
				"CourseRuns":        courseRuns,
				"UnitsDone":         unitsDone,
				"TotalUnits":        totalUnits,
				"TestsDone":         testsDone,
				"TotalTests":        totalTests,
				"TotalFailures":     totalFailures,
				"OpenFailures":      openFailures,
				"HasNextTest":       hasNextTest,
				"NextTest":          nextTest,
				"HasAttended":       hasAttended,
				"DaysSinceAttended": daysSinceAttended,
				"RegisteredAhead":   registeredAhead,
				"StatusText":        statusText,
				"StatusClass":       statusClass,
				"StudentRuns":       studentRuns,
				"UnitRows":          unitRows,
				"Sittings":          sittings,
			},
		})
	}
}

// CourseRunEnrollments shows a run's enrollments page: its roster plus the
// enroll/remove controls.
func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu, canManage := requireCourseAccess(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// TargetRun is one candidate destination for a "Move to another run" action.
		type TargetRun struct {
			ID    int64
			Title string
		}
		type EnrollmentRow struct {
			EnrollmentID int64
			User         models.User
			TargetRuns   []TargetRun
		}
		var enrolled []EnrollmentRow
		erows, err := db.Query(`
			SELECT cre.id, u.id, u.email, u.username, u.first_name, u.last_name
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.course_run_id = ?
			ORDER BY u.last_name, u.first_name, u.username`, runID)
		if err == nil {
			for erows.Next() {
				var row EnrollmentRow
				erows.Scan(&row.EnrollmentID, &row.User.ID, &row.User.Email,
					&row.User.Username, &row.User.FirstName, &row.User.LastName)
				enrolled = append(enrolled, row)
			}
			erows.Close()
		}

		// For each enrolled participant, the candidate destinations are the other
		// runs of this course they are not already enrolled in (which excludes the
		// current run). Listed by title.
		for i := range enrolled {
			trows, err := db.Query(`
				SELECT cr.id, cr.title
				FROM course_runs cr
				WHERE cr.course_id = ?
				  AND cr.id NOT IN (
				      SELECT course_run_id FROM course_run_enrollments WHERE user_id = ?
				  )
				ORDER BY cr.title ASC, cr.id ASC`, course.ID, enrolled[i].User.ID)
			if err != nil {
				continue
			}
			for trows.Next() {
				var tr TargetRun
				if err := trows.Scan(&tr.ID, &tr.Title); err == nil {
					enrolled[i].TargetRuns = append(enrolled[i].TargetRuns, tr)
				}
			}
			trows.Close()
		}

		type Candidate struct {
			CourseUserID int64
			Username     string
			Email        string
		}
		var candidates []Candidate
		crows, err := db.Query(`
			SELECT cu2.id, u.username, u.email
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.course_id = ? AND cu2.is_participant = 1
			  AND u.id NOT IN (SELECT user_id FROM course_run_enrollments WHERE course_run_id = ?)
			ORDER BY u.username`, course.ID, runID)
		if err == nil {
			for crows.Next() {
				var c Candidate
				crows.Scan(&c.CourseUserID, &c.Username, &c.Email)
				candidates = append(candidates, c)
			}
			crows.Close()
		}

		tmpl.Render(w, "courses/course_run_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":        *run,
				"Enrolled":   enrolled,
				"Candidates": candidates,
				"CanManage":  canManage,
			},
		})
	}
}

// CourseRunEnroll enrolls a course participant in a run.
func CourseRunEnroll(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, _, canManage := requireCourseAccess(w, r, db, slug)
		if course == nil {
			return
		}

		redirect := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/enrollments/"

		if !canManage {
			// Refused: the message is shown on the enrollments page itself, which
			// renders it for anyone who may not manage enrollments.
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		courseUserID, _ := strconv.ParseInt(r.FormValue("course_user_id"), 10, 64)

		var targetUserID int64
		var username string
		err = db.QueryRow(`
			SELECT u.id, u.username FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.id = ? AND cu.course_id = ? AND cu.is_participant = 1`,
			courseUserID, course.ID).Scan(&targetUserID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, redirect, http.StatusFound)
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
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, run.Title)})
		http.Redirect(w, r, redirect, http.StatusFound)
	}
}

// CourseRunRemove removes a participant from a run.
func CourseRunRemove(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		enrollmentID, _ := strconv.ParseInt(r.PathValue("eid"), 10, 64)

		course, _, canManage := requireCourseAccess(w, r, db, slug)
		if course == nil {
			return
		}

		redirect := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/enrollments/"

		if !canManage {
			// Refused: the message is shown on the enrollments page itself, which
			// renders it for anyone who may not manage enrollments.
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		var username string
		err = db.QueryRow(`
			SELECT u.username FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.id = ? AND cre.course_run_id = ?`,
			enrollmentID, runID).Scan(&username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Enrollment not found."})
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}

		db.Exec(`DELETE FROM course_run_enrollments WHERE id = ? AND course_run_id = ?`, enrollmentID, runID)
		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, run.Title)})
		http.Redirect(w, r, redirect, http.StatusFound)
	}
}

// CourseRunMove moves a participant from one run to another run of the same
// course, leaving every recorded result intact (results are tied to test
// registrations, not to the enrollment).
func CourseRunMove(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		enrollmentID, _ := strconv.ParseInt(r.PathValue("eid"), 10, 64)

		course, _, canManage := requireCourseAccess(w, r, db, slug)
		if course == nil {
			return
		}

		redirect := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/enrollments/"

		if !canManage {
			// Refused: the message is shown on the enrollments page itself, which
			// renders it for anyone who may not manage enrollments.
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}

		if _, err := loadCourseRun(db, runID, course.ID); err != nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		targetRunID, _ := strconv.ParseInt(r.FormValue("target_run_id"), 10, 64)

		// The enrollment being moved, with its participant.
		var targetUserID int64
		var username string
		err := db.QueryRow(`
			SELECT u.id, u.username FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.id = ? AND cre.course_run_id = ?`,
			enrollmentID, runID).Scan(&targetUserID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Enrollment not found."})
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}

		// The destination must be another run of this course, and must not be the
		// run being moved from.
		targetRun, err := loadCourseRun(db, targetRunID, course.ID)
		if err != nil || targetRun.ID == runID {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid destination run."})
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}

		// A participant is never enrolled in the same run twice.
		var already int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			targetUserID, targetRunID).Scan(&already)
		if already > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant is already enrolled in that run."})
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}

		var seq int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id IN (SELECT id FROM course_runs WHERE course_id = ?)`,
			targetUserID, course.ID).Scan(&seq)

		if _, err := db.Exec(`
			INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id, sequence)
			VALUES (?, ?, ?)`, targetUserID, targetRunID, seq+1); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not move participant."})
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}
		db.Exec(`DELETE FROM course_run_enrollments WHERE id = ? AND course_run_id = ?`, enrollmentID, runID)

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s to %s.", username, targetRun.Title)})
		http.Redirect(w, r, redirect, http.StatusFound)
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
			       res.attended, res.score_percentage, res.passed, res.notes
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
			var scorePct sql.NullFloat64
			var passed sql.NullInt64
			var notes sql.NullString
			rows.Scan(&email, &firstName, &lastName, &testTitle, &testNum,
				&registeredAt, &attended, &scorePct, &passed, &notes)

			cw.Write([]string{
				email, firstName, lastName, testTitle, strconv.Itoa(testNum),
				registeredAt.Format("2006-01-02 15:04"),
				nullIntToStr(attended), nullFloatToStr(scorePct),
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
			       res.id, res.attended, res.score_percentage, res.passed, res.notes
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
			var resScorePct sql.NullFloat64
			var resNotes sql.NullString
			rows.Scan(
				&row.Reg.ID, &row.Reg.UserID, &row.Reg.TestID, &row.Reg.TestDateID,
				&row.User.Email, &row.User.FirstName, &row.User.LastName,
				&row.Test.ID, &row.Test.RunningNumber, &row.Test.Title,
				&resID, &resAttended, &resScorePct, &resPassed, &resNotes,
			)
			if resID.Valid {
				res := &models.TestResult{
					ID:                 resID.Int64,
					TestRegistrationID: row.Reg.ID,
					Attended:           resAttended.Int64 == 1,
					Notes:              resNotes.String,
				}
				if resScorePct.Valid {
					pct := resScorePct.Float64
					res.ScorePercentage = &pct
				}
				if resPassed.Valid {
					passed := resPassed.Int64 == 1
					res.Passed = &passed
				}
				row.Result = res
			}
			registrations = append(registrations, row)
		}

		// All tests of the course, offered (by title) in the add and change-test
		// controls.
		var courseTests []models.Test
		trows, err := db.Query(`
			SELECT id, course_id, running_number, title, description, after_unit_id
			FROM tests WHERE course_id = ? ORDER BY running_number ASC`, course.ID)
		if err == nil {
			for trows.Next() {
				var t models.Test
				if err := trows.Scan(&t.ID, &t.CourseID, &t.RunningNumber, &t.Title, &t.Description, &t.AfterUnitID); err == nil {
					courseTests = append(courseTests, t)
				}
			}
			trows.Close()
		}

		// Candidate participants for the "Add participant" control: every
		// participant of the course, shown by username.
		type ParticipantCandidate struct {
			UserID   int64
			Username string
		}
		var candidates []ParticipantCandidate
		crows, err := db.Query(`
			SELECT u.id, u.username
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.is_participant = 1
			ORDER BY u.username`, course.ID)
		if err == nil {
			for crows.Next() {
				var c ParticipantCandidate
				if err := crows.Scan(&c.UserID, &c.Username); err == nil {
					candidates = append(candidates, c)
				}
			}
			crows.Close()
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
				"CourseTests":   courseTests,
				"Candidates":    candidates,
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

		// Validate every submitted score before persisting anything, so that an
		// out-of-range value rejects the whole save and leaves stored scores
		// unchanged rather than partially applying.
		scores := make(map[int64]*float64, len(regIDs))
		for _, regID := range regIDs {
			key := strconv.FormatInt(regID, 10)
			pctStr := strings.TrimSpace(r.FormValue("percentage_" + key))
			if pctStr == "" {
				continue
			}
			pct, err := strconv.ParseFloat(pctStr, 64)
			if err != nil || pct < 0 || pct > 100 {
				SetFlash(w, FlashMessage{Type: "error", Message: "Score must be a percentage between 0 and 100. Nothing was saved."})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
				return
			}
			v := pct
			scores[regID] = &v
		}

		for _, regID := range regIDs {
			key := strconv.FormatInt(regID, 10)
			attended := r.FormValue("attended_"+key) == "1"
			passedStr := r.FormValue("passed_"+key)
			notes := r.FormValue("notes_"+key)

			scorePct := scores[regID]
			var passed *bool
			if passedStr == "1" {
				t := true
				passed = &t
			} else if passedStr == "0" {
				f := false
				passed = &f
			}

			_, err = db.Exec(`
				INSERT INTO test_results (test_registration_id, attended, score_percentage, passed, notes, recorded_by_id)
				VALUES (?, ?, ?, ?, ?, ?)
				ON CONFLICT(test_registration_id) DO UPDATE SET
					attended = excluded.attended,
					score_percentage = excluded.score_percentage,
					passed = excluded.passed,
					notes = excluded.notes,
					recorded_at = CURRENT_TIMESTAMP,
					recorded_by_id = excluded.recorded_by_id`,
				regID, boolToInt(attended), scorePct, passed, notes, user.ID)
			if err != nil {
				// Log but continue
				_ = err
			}
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Results saved."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
	}
}

// nextNotPassedTestID returns the id of the participant's next not-yet-passed
// test — the lowest-numbered test of the course for which they have no recorded
// passing result (attended and passed). Returns 0 if they have passed every
// test (or the course has none).
func nextNotPassedTestID(db *sql.DB, courseID, userID int64) int64 {
	rows, err := db.Query(`SELECT id FROM tests WHERE course_id = ? ORDER BY running_number ASC`, courseID)
	if err != nil {
		return 0
	}
	defer rows.Close()
	var testIDs []int64
	for rows.Next() {
		var id int64
		if err := rows.Scan(&id); err == nil {
			testIDs = append(testIDs, id)
		}
	}
	for _, id := range testIDs {
		var passed int
		db.QueryRow(`
			SELECT COUNT(*) FROM test_registrations tr
			JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.user_id = ? AND tr.test_id = ? AND res.attended = 1 AND res.passed = 1`,
			userID, id).Scan(&passed)
		if passed == 0 {
			return id
		}
	}
	return 0
}

// testDateCourseID verifies a test date belongs to the given course and returns
// its course id (via its run). Returns the course id found and whether the
// lookup succeeded.
func testDateCourseID(db *sql.DB, testDateID int64) (int64, bool) {
	var courseID int64
	err := db.QueryRow(`
		SELECT cr.course_id FROM test_dates td
		JOIN course_runs cr ON cr.id = td.course_run_id
		WHERE td.id = ?`, testDateID).Scan(&courseID)
	if err != nil {
		return 0, false
	}
	return courseID, true
}

// resolveResultTest reads the chosen test from the form (form field "test_id"),
// falling back to the participant's next not-yet-passed test when none is
// chosen. It verifies the test belongs to the course. It returns the resolved
// test id and title, or an empty message-carrying error string on failure.
func resolveResultTest(db *sql.DB, r *http.Request, courseID, userID int64) (int64, string, string) {
	testID, _ := strconv.ParseInt(strings.TrimSpace(r.FormValue("test_id")), 10, 64)
	if testID == 0 {
		testID = nextNotPassedTestID(db, courseID, userID)
		if testID == 0 {
			return 0, "", "Please choose a test — this participant has already passed every test."
		}
	}
	var title string
	err := db.QueryRow(`SELECT title FROM tests WHERE id = ? AND course_id = ?`, testID, courseID).Scan(&title)
	if err != nil {
		return 0, "", "Test not found."
	}
	return testID, title, ""
}

// AddTestRegistration registers a walk-in: a course participant not already
// registered for the chosen test on this test date. It never records a result.
func AddTestRegistration(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		testDateIDStr := r.PathValue("id")
		testDateID, _ := strconv.ParseInt(testDateIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		redirect := "/courses/" + slug + "/instructor/test-dates/" + testDateIDStr + "/results/"

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		if cid, ok := testDateCourseID(db, testDateID); !ok || cid != course.ID {
			http.NotFound(w, r)
			return
		}

		userID, _ := strconv.ParseInt(r.FormValue("user_id"), 10, 64)
		var username string
		err := db.QueryRow(`
			SELECT u.username FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.user_id = ? AND cu.course_id = ? AND cu.is_participant = 1`,
			userID, course.ID).Scan(&username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}

		testID, testTitle, msg := resolveResultTest(db, r, course.ID, userID)
		if msg != "" {
			SetFlash(w, FlashMessage{Type: "error", Message: msg})
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}

		var dup int
		db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE user_id = ? AND test_id = ? AND test_date_id = ?`,
			userID, testID, testDateID).Scan(&dup)
		if dup > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already registered for %s on this date.", username, testTitle)})
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}

		_, err = db.Exec(`INSERT INTO test_registrations (user_id, test_id, test_date_id) VALUES (?, ?, ?)`,
			userID, testID, testDateID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not register participant."})
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Registered %s for %s.", username, testTitle)})
		http.Redirect(w, r, redirect, http.StatusFound)
	}
}

// ChangeTestRegistrationTest re-points an existing registration on this date to
// a different test of the course, leaving any recorded result intact. It never
// records or changes a result.
func ChangeTestRegistrationTest(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		testDateIDStr := r.PathValue("id")
		testDateID, _ := strconv.ParseInt(testDateIDStr, 10, 64)
		regID, _ := strconv.ParseInt(r.PathValue("rid"), 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		redirect := "/courses/" + slug + "/instructor/test-dates/" + testDateIDStr + "/results/"

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		if cid, ok := testDateCourseID(db, testDateID); !ok || cid != course.ID {
			http.NotFound(w, r)
			return
		}

		var userID int64
		var username string
		err := db.QueryRow(`
			SELECT tr.user_id, u.username FROM test_registrations tr
			JOIN users u ON u.id = tr.user_id
			WHERE tr.id = ? AND tr.test_date_id = ?`, regID, testDateID).Scan(&userID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Registration not found."})
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}

		testID, testTitle, msg := resolveResultTest(db, r, course.ID, userID)
		if msg != "" {
			SetFlash(w, FlashMessage{Type: "error", Message: msg})
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}

		var dup int
		db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE user_id = ? AND test_id = ? AND test_date_id = ? AND id != ?`,
			userID, testID, testDateID, regID).Scan(&dup)
		if dup > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already registered for %s on this date.", username, testTitle)})
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}

		_, err = db.Exec(`UPDATE test_registrations SET test_id = ? WHERE id = ?`, testID, regID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not change the registration's test."})
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s's registration to %s.", username, testTitle)})
		http.Redirect(w, r, redirect, http.StatusFound)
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
