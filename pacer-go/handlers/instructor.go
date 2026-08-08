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

// semesterRegex validates the semester format: YYYY-SS or YYYY-WS.
var semesterRegex = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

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

// canMutate checks if the current user can perform mutations on this course
// (instructor of the course or staff user). Returns true and the course/cu,
// or false and whatever course/cu were loaded (may be nil).
func canMutate(db *sql.DB, slug string, userID int64, isStaff bool) (bool, *models.Course, *models.CourseUser) {
	if isStaff {
		course, cu, _ := LoadCourseAndCourseUser(db, slug, userID)
		return true, course, cu
	}
	course, cu, err := LoadCourseAndCourseUser(db, slug, userID)
	if err != nil || course == nil {
		return false, nil, nil
	}
	if cu == nil || !cu.IsInstructor {
		return false, course, cu
	}
	return true, course, cu
}

// requireMutationAuth checks instructor/staff access for mutating operations.
// On failure, sets a flash message and redirects back to referrerURL.
func requireMutationAuth(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string, user *models.User, referrerURL string) (*models.Course, *models.CourseUser) {
	ok, course, cu := canMutate(db, slug, user.ID, user.IsStaff)
	if !ok {
		SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can change enrollments."})
		http.Redirect(w, r, referrerURL, http.StatusSeeOther)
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
				"ActiveRuns":       loadActiveRunsForInstructorQuiet(db, course.ID, user.ID),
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
				"ActiveRuns":   loadActiveRunsForInstructorQuiet(db, course.ID, user.ID),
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
				"ActiveRuns": loadActiveRunsForInstructorQuiet(db, course.ID, user.ID),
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
				"ActiveRuns":   loadActiveRunsForInstructorQuiet(db, course.ID, user.ID),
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

// ManageCourseRuns shows the course runs list as a sortable/filterable table.
func ManageCourseRuns(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Filters from query string
		statusFilter := r.URL.Query().Get("status")
		scope := r.URL.Query().Get("scope")

		// Build WHERE clause
		whereParts := []string{"course_id = ?"}
		args := []any{course.ID}

		if statusFilter != "" && statusFilter != "all" {
			whereParts = append(whereParts, "status = ?")
			args = append(args, statusFilter)
		}

		if scope == "mine" {
			whereParts = append(whereParts, "instructor_id = ?")
			args = append(args, user.ID)
		}

		query := `SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks,
			test_date_count, enrollment_open, semester, study_program, course_level, instructor_id, status
			FROM course_runs WHERE ` + strings.Join(whereParts, " AND ") + `
			ORDER BY CASE WHEN semester IS NULL THEN 1 ELSE 0 END,
			         semester DESC,
			         study_program ASC,
			         course_level ASC`

		rows, err := db.Query(query, args...)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type RunItem struct {
			Run             models.CourseRun
			InstructorName  string
			TestDateCount   int
			EnrollmentCount int
		}
		var runItems []RunItem
		for rows.Next() {
			var item RunItem
			var excludedJSON string
			if err := rows.Scan(
				&item.Run.ID, &item.Run.CourseID, &item.Run.Title, &item.Run.StartDate, &item.Run.EndDate,
				&item.Run.Weeks, &excludedJSON, &item.Run.TestDateCount, &item.Run.EnrollmentOpen,
				&item.Run.Semester, &item.Run.StudyProgram, &item.Run.CourseLevel,
				&item.Run.InstructorID, &item.Run.Status,
			); err != nil {
				continue
			}
			json.Unmarshal([]byte(excludedJSON), &item.Run.ExcludedWeeks)

			// Count test dates
			db.QueryRow(`SELECT COUNT(*) FROM test_dates WHERE course_run_id = ?`, item.Run.ID).Scan(&item.TestDateCount)

			// Count enrollments (exclude staff users; exclude demo run enrollments)
			db.QueryRow(`
				SELECT COUNT(*) FROM course_run_enrollments cre2
				JOIN users u ON u.id = cre2.user_id
				WHERE cre2.course_run_id = ? AND u.is_staff = 0`, item.Run.ID).Scan(&item.EnrollmentCount)

			// Load instructor name
			if item.Run.InstructorID.Valid {
				err := db.QueryRow(`SELECT username FROM users WHERE id = ?`, item.Run.InstructorID.Int64).Scan(&item.InstructorName)
				_ = err // Empty string on error is fine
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
				"CourseRuns":   runItems,
				"StatusFilter": statusFilter,
				"Scope":        scope,
				"ActiveRuns":   loadActiveRunsForInstructorQuiet(db, course.ID, user.ID),
			},
		})
	}
}

// loadCourseRunWithInstructor loads a course run by ID with instructor name.
func loadCourseRunWithInstructor(db *sql.DB, runID, courseID int64) (models.CourseRun, string, error) {
	var run models.CourseRun
	var excludedJSON string
	var instructorName sql.NullString
	err := db.QueryRow(`
		SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date,
		       cr.weeks, cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
		       cr.semester, cr.study_program, cr.course_level, cr.instructor_id, cr.status,
		       u.username
		FROM course_runs cr
		LEFT JOIN users u ON u.id = cr.instructor_id
		WHERE cr.id = ? AND cr.course_id = ?`, runID, courseID).Scan(
		&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.EndDate,
		&run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
		&run.Semester, &run.StudyProgram, &run.CourseLevel,
		&run.InstructorID, &run.Status,
		&instructorName,
	)
	if err != nil {
		return run, "", err
	}
	json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
	return run, instructorName.String, nil
}

// loadInstructorCandidates returns all candidate users for the instructor dropdown:
// every staff user + every instructor of the course. If a currently assigned instructor
// exists but isn't in either set, they are added too.
func loadInstructorCandidates(db *sql.DB, courseID int64, currentInstructorID sql.NullInt64) ([]models.User, error) {
	query := `SELECT DISTINCT u.id, u.email, u.username, u.password, u.first_name, u.last_name,
			      u.is_staff, u.is_superuser, u.is_active, u.date_joined
		   FROM users u
		   WHERE u.is_staff = 1 OR u.id IN (
		       SELECT cu.user_id FROM course_users cu WHERE cu.course_id = ? AND cu.is_instructor = 1
		   )
		   ORDER BY u.username`

	if currentInstructorID.Valid {
		query = fmt.Sprintf(`SELECT DISTINCT u.id, u.email, u.username, u.password, u.first_name, u.last_name,
			      u.is_staff, u.is_superuser, u.is_active, u.date_joined
		   FROM users u
		   WHERE u.is_staff = 1 OR u.id IN (
		       SELECT cu.user_id FROM course_users cu WHERE cu.course_id = %%d AND cu.is_instructor = 1
		   ) OR u.id = %d
		   ORDER BY u.username`, currentInstructorID.Int64)
	}

	rows, err := db.Query(query, courseID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var users []models.User
	for rows.Next() {
		var u models.User
		var dj string
		if err := rows.Scan(&u.ID, &u.Email, &u.Username, &u.Password,
			&u.FirstName, &u.LastName, &u.IsStaff, &u.IsSuperuser,
			&u.IsActive, &dj); err != nil {
			continue
		}
		u.DateJoined, _ = time.Parse("2006-01-02 15:04:05", dj)
		users = append(users, u)
	}
	return users, rows.Err()
}

// parseRunForm extracts common form fields from a course run create/edit POST request.
type runFormData struct {
	Title          string
	Semester       string
	StudyProgram   string
	CourseLevel    string
	Status         string
	StartDate      string
	EndDate        string
	Weeks          int
	TestDateCount  int
	ExcludedWeeks  models.ExcludedWeeks
	InstructorID   sql.NullInt64
}

func parseRunForm(r *http.Request) runFormData {
	data := runFormData{
		Weeks:         12,
		TestDateCount: 6,
	}
	data.Title = r.FormValue("title")
	data.Semester = r.FormValue("semester")
	data.StudyProgram = r.FormValue("study_program")
	data.CourseLevel = r.FormValue("course_level")
	data.Status = r.FormValue("status")
	if data.Status == "" {
		data.Status = "active"
	}
	data.StartDate = r.FormValue("start_date")
	data.EndDate = r.FormValue("end_date")

	if weeks, err := strconv.Atoi(r.FormValue("weeks")); err == nil && weeks >= 1 {
		data.Weeks = weeks
	}
	if tdc, err := strconv.Atoi(r.FormValue("test_date_count")); err == nil && tdc >= 0 {
		data.TestDateCount = tdc
	}

	excludedStr := r.FormValue("excluded_weeks")
	if excludedStr != "" {
		for _, w := range strings.Split(excludedStr, ",") {
			w = strings.TrimSpace(w)
			if n, err := strconv.Atoi(w); err == nil && n > 0 {
				data.ExcludedWeeks = append(data.ExcludedWeeks, n)
			}
		}
	}

	instructorIDStr := r.FormValue("instructor")
	if instructorIDStr != "" {
		if id, err := strconv.ParseInt(instructorIDStr, 10, 64); err == nil && id > 0 {
			data.InstructorID = sql.NullInt64{Valid: true, Int64: id}
		}
	}

	return data
}

// runFormDataToSQL converts form data to SQL-ready values.
func runFormDataToSQL(data runFormData) (semester, studyProgram, courseLevel sql.NullString, excludedJSON string) {
	if data.Semester != "" {
		semester = sql.NullString{Valid: true, String: data.Semester}
	}
	if data.StudyProgram != "" {
		studyProgram = sql.NullString{Valid: true, String: data.StudyProgram}
	}
	if data.CourseLevel != "" {
		courseLevel = sql.NullString{Valid: true, String: data.CourseLevel}
	}
	excludedJSON = "[]"
	if len(data.ExcludedWeeks) > 0 {
		jsonBytes, _ := json.Marshal(data.ExcludedWeeks)
		excludedJSON = string(jsonBytes)
	}
	return
}

// CourseRunForm handles GET/POST for /courseruns/new (create course run).
func CourseRunForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")

		course, cu := requireInstructorForMethod(w, r, db, slug, r.Method == "GET")
		if course == nil {
			return
		}

		if r.Method == http.MethodPost {
			if err := r.ParseForm(); err != nil {
				http.Error(w, "bad request", http.StatusBadRequest)
				return
			}

			data := parseRunForm(r)

			if data.Status != "demo" && data.Semester != "" {
				if !semesterRegex.MatchString(data.Semester) {
					SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
					http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new", http.StatusSeeOther)
					return
				}
			}

			semNS, spNS, clNS, excludedJSON := runFormDataToSQL(data)

			_, err := db.Exec(`
				INSERT INTO course_runs (course_id, title, start_date, end_date, weeks, excluded_weeks, test_date_count,
				    semester, study_program, course_level, instructor_id, status)
				VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
				course.ID, data.Title, data.StartDate, data.EndDate, data.Weeks, excludedJSON, data.TestDateCount,
				semNS, spNS, clNS, data.InstructorID, data.Status,
			)
			if err != nil {
				SetFlash(w, FlashMessage{Type: "error", Message: "Could not create course run."})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new", http.StatusSeeOther)
				return
			}

			SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/", http.StatusSeeOther)
			return
		}

		// GET - show form
		user := MustGetUser(r)
		flash := ConsumeFlash(w, r)

		candidates, _ := loadInstructorCandidates(db, course.ID, sql.NullInt64{})

		tmpl.Render(w, "courses/course_run_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Editing":             false,
				"Run":                 models.CourseRun{Status: "active", Weeks: 12, TestDateCount: 6},
				"Instructors":         candidates,
				"CurrentInstructorID": int64(0),
				"ActiveRuns":          loadActiveRunsForInstructorQuiet(db, course.ID, user.ID),
			},
		})
	}
}

// CourseRunEditAction handles GET/POST for /courseruns/{id}/edit.
func CourseRunEditAction(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		if err != nil || runID <= 0 {
			http.NotFound(w, r)
			return
		}

		course, cu := requireInstructorForMethod(w, r, db, slug, r.Method == "GET")
		if course == nil {
			return
		}

		handleCourseRunEdit(db, tmpl, w, r, slug, runID, course, cu)
	}
}

// RunTestDatesAction handles GET for /courseruns/{id}/testdates.
func RunTestDatesAction(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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

func handleCourseRunEdit(db *sql.DB, tmpl TemplateRenderer, w http.ResponseWriter, r *http.Request, slug string, runID int64, course *models.Course, cu *models.CourseUser) {
	if r.Method == http.MethodPost {
		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		// Verify run belongs to this course
		var existingStatus string
		err := db.QueryRow(`SELECT status FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(&existingStatus)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		data := parseRunForm(r)

		if data.Status != "demo" && data.Semester != "" {
			if !semesterRegex.MatchString(data.Semester) {
				SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/edit", http.StatusSeeOther)
				return
			}
		}

		semNS, spNS, clNS, excludedJSON := runFormDataToSQL(data)

		_, err = db.Exec(`
			UPDATE course_runs SET
				title = ?, start_date = ?, end_date = ?, weeks = ?, excluded_weeks = ?, test_date_count = ?,
				semester = ?, study_program = ?, course_level = ?, instructor_id = ?, status = ?
			WHERE id = ? AND course_id = ?`,
			data.Title, data.StartDate, data.EndDate, data.Weeks, excludedJSON, data.TestDateCount,
			semNS, spNS, clNS, data.InstructorID, data.Status,
			runID, course.ID,
		)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not update course run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/edit", http.StatusSeeOther)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/", http.StatusSeeOther)
		return
	}

	// GET - show edit form
	user := MustGetUser(r)
	flash := ConsumeFlash(w, r)

	run, _, err := loadCourseRunWithInstructor(db, runID, course.ID)
	if err != nil {
		http.NotFound(w, r)
		return
	}

	candidates, _ := loadInstructorCandidates(db, course.ID, run.InstructorID)

	currentInstructorID := int64(0)
	if run.InstructorID.Valid {
		currentInstructorID = run.InstructorID.Int64
	}

	tmpl.Render(w, "courses/course_run_form.html", PageData{
		User:       user,
		Course:     course,
		CourseUser: cu,
		Flash:      flash,
		ActiveTab:  "instructor",
		Data: map[string]any{
			"Editing":             true,
			"Run":                 run,
			"Instructors":         candidates,
			"CurrentInstructorID": currentInstructorID,
			"ActiveRuns":          loadActiveRunsForInstructorQuiet(db, course.ID, user.ID),
		},
	})
}

func handleRunTestDates(db *sql.DB, tmpl TemplateRenderer, w http.ResponseWriter, r *http.Request, slug string, runID int64, course *models.Course) {
	user := MustGetUser(r)
	flash := ConsumeFlash(w, r)

	cu, _ := loadCourseUserForCourse(db, course.ID, user.ID)

	run, _, err := loadCourseRunWithInstructor(db, runID, course.ID)
	if err != nil {
		http.NotFound(w, r)
		return
	}

	type TestDateItem struct {
		TestDate          models.TestDate
		RegistrationCount int
		ResultCount       int
	}
	tdRows, err := db.Query(`SELECT id, course_run_id, scheduled_at, registration_deadline
		FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, runID)
	if err != nil {
		http.Error(w, "db error", http.StatusInternalServerError)
		return
	}
	defer tdRows.Close()

	var testDates []TestDateItem
	for tdRows.Next() {
		var td TestDateItem
		tdRows.Scan(&td.TestDate.ID, &td.TestDate.CourseRunID, &td.TestDate.ScheduledAt, &td.TestDate.RegistrationDeadline)
		db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ?`, td.TestDate.ID).Scan(&td.RegistrationCount)
		var resCount int
		db.QueryRow(`SELECT COUNT(*) FROM test_results tr JOIN test_registrations tre ON tre.id = tr.test_registration_id WHERE tre.test_date_id = ?`, td.TestDate.ID).Scan(&resCount)
		td.ResultCount = resCount
		testDates = append(testDates, td)
	}

	tmpl.Render(w, "courses/run_test_dates.html", PageData{
		User:       user,
		Course:     course,
		CourseUser: cu,
		Flash:      flash,
		ActiveTab:  "instructor",
		Data: map[string]any{
			"Run":        run,
			"TestDates":  testDates,
			"ActiveRuns": loadActiveRunsForInstructorQuiet(db, course.ID, user.ID),
		},
	})
}

// requireInstructorForMethod checks instructor access; for POST requests it skips flash consumption.
func requireInstructorForMethod(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string, needsFlash bool) (*models.Course, *models.CourseUser) {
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

// loadCourseUserForCourse loads a user's course_user record for a given course.
func loadCourseUserForCourse(db *sql.DB, courseID, userID int64) (*models.CourseUser, error) {
	var cu models.CourseUser
	err := db.QueryRow(`
		SELECT id, user_id, course_id, is_participant, is_instructor, pace, granted_at, updated_at
		FROM course_users WHERE user_id = ? AND course_id = ?`, userID, courseID).Scan(
		&cu.ID, &cu.UserID, &cu.CourseID, &cu.IsParticipant, &cu.IsInstructor,
		&cu.Pace, &cu.GrantedAt, &cu.UpdatedAt,
	)
	if err != nil {
		return nil, err
	}
	return &cu, nil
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
				"ActiveRuns": loadActiveRunsForInstructorQuiet(db, course.ID, user.ID),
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
				"ActiveRuns":    loadActiveRunsForInstructorQuiet(db, course.ID, user.ID),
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

		// Read query params for walk-in form (participant/test pre-selection after redirect)
		walkInParticipantID := r.URL.Query().Get("participant_id")
		walkInTestID := r.URL.Query().Get("test_id")

		type RegistrationRow struct {
			Reg                   models.TestRegistration
			User                  models.User
			Test                  models.Test
			Result                *models.TestResult
			NextNotPassedTestID   sql.NullInt64 // for change-test defaulting
		}

		rows, err := db.Query(`
			SELECT tr.id, tr.user_id, tr.test_id, tr.test_date_id,
			       u.email, u.username, u.first_name, u.last_name,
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
				&row.User.Email, &row.User.Username, &row.User.FirstName, &row.User.LastName,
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
					sc := resScore.Float64
					res.Score = &sc
				}
				if resPassed.Valid {
					passed := resPassed.Int64 == 1
					res.Passed = &passed
				}
				row.Result = res
			}
			// Compute next not-passed test for change-test defaulting
			row.NextNotPassedTestID = getNextNotPassedTest(db, course.ID, row.Reg.UserID)
			registrations = append(registrations, row)
		}

		// Load all course tests (for walk-in and change-test selects)
		allTestRows, err := db.Query(`SELECT id, running_number, title FROM tests WHERE course_id = ? ORDER BY running_number ASC`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var allTests []models.Test
		if allTestRows != nil {
			for allTestRows.Next() {
				var t models.Test
				allTestRows.Scan(&t.ID, &t.RunningNumber, &t.Title)
				allTests = append(allTests, t)
			}
			allTestRows.Close()
		}

		// Load available participants (course participants not already registered for this test date)
		type AvailableParticipant struct {
			User                 models.User
			NextNotPassedTestID  sql.NullInt64
			NextNotPassedTestIdx int // index into allTests slice, -1 if none
		}
		availRows, err := db.Query(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.is_participant = 1
			ORDER BY u.username`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer availRows.Close()

		var available []AvailableParticipant
		for availRows.Next() {
			var ap AvailableParticipant
			availRows.Scan(&ap.User.ID, &ap.User.Email, &ap.User.Username, &ap.User.FirstName, &ap.User.LastName)

			// Find next not-passed test for this participant
			nextTestID := getNextNotPassedTest(db, course.ID, ap.User.ID)
			if nextTestID.Valid {
				ap.NextNotPassedTestID = nextTestID
				// Find index into allTests
				for i, t := range allTests {
					if t.ID == nextTestID.Int64 {
						ap.NextNotPassedTestIdx = i
						break
					}
				}
			}

			available = append(available, ap)
		}

		tmpl.Render(w, "courses/record_test_results.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"TestDate":        td,
				"Registrations":   registrations,
				"AllTests":        allTests,
				"Available":           available,
				"WalkInParticipantID": walkInParticipantID,
				"WalkInTestID":        walkInTestID,
				"ActiveRuns":          loadActiveRunsForInstructorQuiet(db, course.ID, user.ID),
			},
		})
	}
}

// getNextNotPassedTest returns the ID of the lowest-numbered test for which
// the given user has no recorded passing result in this course.
func getNextNotPassedTest(db *sql.DB, courseID, userID int64) sql.NullInt64 {
	var id sql.NullInt64
	err := db.QueryRow(`
		SELECT t.id FROM tests t
		WHERE t.course_id = ?
		  AND t.id NOT IN (
			SELECT tre.test_id FROM test_registrations tre
			JOIN test_results tr ON tr.test_registration_id = tre.id
			WHERE tre.user_id = ? AND tr.passed = 1
		  )
		ORDER BY t.running_number ASC
		LIMIT 1`, courseID, userID).Scan(&id)
	if err != nil {
		return sql.NullInt64{}
	}
	return id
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
			attendedStr := r.FormValue("attended_" + key)
			scoreStr := r.FormValue("score_" + key)
			passedStr := r.FormValue("passed_" + key)
			notes := r.FormValue("notes_" + key)

			// Determine if there is data to save from this row:
			// - Checkbox checked (attended) → definitely save
			// - Score field has content → save (grade data)
			// - Passed field set to pass/fail → save (grade data)
			// - Notes field has content → save (notes data)
			hasData := attendedStr == "on" || scoreStr != "" || passedStr != "" || notes != ""
			if !hasData {
				continue // No data from this row — skip saving
			}
			attended := attendedStr == "on"

			var score *float64
			if scoreStr != "" {
				s, err := strconv.ParseFloat(scoreStr, 64)
				if err == nil {
					if s < 0 || s > 100 {
						SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("Score for registration %d must be between 0 and 100 (got %s).", regID, scoreStr)})
						http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
						return
					}
					score = &s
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
				regID, boolToInt(attended), score, passed, notes, user.ID)
			if err != nil {
				// Log but continue
				_ = err
			}
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Results saved."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
	}
}

// RegisterWalkIn registers a participant who is not already registered for the
// chosen test on this date (POST from the record-results page's walk-in form).
func RegisterWalkIn(db *sql.DB) http.HandlerFunc {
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

		// Verify test date belongs to course
		var runCourseID int64
		err := db.QueryRow(`SELECT cr.course_id FROM test_dates td JOIN course_runs cr ON cr.id = td.course_run_id WHERE td.id = ?`, testDateID).Scan(&runCourseID)
		if err != nil || runCourseID != course.ID {
			http.NotFound(w, r)
			return
		}

		participantIDStr := r.FormValue("participant_id")
		testIDStr := r.FormValue("test_id")

		participantID, err := strconv.ParseInt(participantIDStr, 10, 64)
		if err != nil || participantID <= 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid participant selected."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
			return
		}

		// Verify participant is a course participant
		var isParticipant int
		err = db.QueryRow(`SELECT COUNT(*) FROM course_users WHERE user_id = ? AND course_id = ? AND is_participant = 1`,
			participantID, course.ID).Scan(&isParticipant)
		if err != nil || isParticipant == 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found in this course."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
			return
		}

		testID := int64(0)
		if testIDStr != "" {
			var parseErr error
			testID, parseErr = strconv.ParseInt(testIDStr, 10, 64)
			if parseErr != nil || testID <= 0 {
				testID = 0
			}
		}
		if testID == 0 {
			// No specific test chosen — default to participant's next not-passed test
			nextTestID := getNextNotPassedTest(db, course.ID, participantID)
			if !nextTestID.Valid {
				SetFlash(w, FlashMessage{Type: "error", Message: "Participant has passed all tests; please choose a test explicitly."})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
				return
			}
			testID = nextTestID.Int64
		}

		// Verify test belongs to this course
		var testCourseID int64
		err = db.QueryRow(`SELECT course_id FROM tests WHERE id = ?`, testID).Scan(&testCourseID)
		if err != nil || testCourseID != course.ID {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid test selected."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
			return
		}

		// Check for duplicate registration (same user, same test, same date)
		var existing int
		db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE user_id = ? AND test_id = ? AND test_date_id = ?`,
			participantID, testID, testDateID).Scan(&existing)
		if existing > 0 {
			var testTitle string
			db.QueryRow(`SELECT title FROM tests WHERE id = ?`, testID).Scan(&testTitle)
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("Participant is already registered for %s on this date.", testTitle)})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
			return
		}

		// Insert the registration
		db.Exec(`INSERT INTO test_registrations (user_id, test_id, test_date_id) VALUES (?, ?, ?)`,
			participantID, testID, testDateID)

		// Get names for flash message
		var username string
		db.QueryRow(`SELECT username FROM users WHERE id = ?`, participantID).Scan(&username)
		var testTitle string
		db.QueryRow(`SELECT title FROM tests WHERE id = ?`, testID).Scan(&testTitle)

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Registered %s for %s.", username, testTitle)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
	}
}

// ChangeRegistrationTest changes a registration's test to a different one on the same date.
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

		// Verify test date belongs to course
		var runCourseID int64
		err := db.QueryRow(`SELECT cr.course_id FROM test_dates td JOIN course_runs cr ON cr.id = td.course_run_id WHERE td.id = ?`, testDateID).Scan(&runCourseID)
		if err != nil || runCourseID != course.ID {
			http.NotFound(w, r)
			return
		}

		regIDStr := r.FormValue("registration_id")
		testIDStr := r.FormValue("change_test_id")

		regID, err := strconv.ParseInt(regIDStr, 10, 64)
		if err != nil || regID <= 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid registration."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
			return
		}

		testID, err := strconv.ParseInt(testIDStr, 10, 64)
		if err != nil || testID <= 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "No test selected. Please choose a test."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
			return
		}

		// Verify test belongs to this course
		var testCourseID int64
		err = db.QueryRow(`SELECT course_id FROM tests WHERE id = ?`, testID).Scan(&testCourseID)
		if err != nil || testCourseID != course.ID {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid test selected."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
			return
		}

		// Verify registration belongs to this test date
		var regUserID int64
		err = db.QueryRow(`SELECT user_id FROM test_registrations WHERE id = ? AND test_date_id = ?`,
			regID, testDateID).Scan(&regUserID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Registration not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
			return
		}

		// Check for duplicate (same user, new test, same date)
		var existing int
		db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE user_id = ? AND test_id = ? AND test_date_id = ?`,
			regUserID, testID, testDateID).Scan(&existing)
		if existing > 0 {
			var testTitle string
			db.QueryRow(`SELECT title FROM tests WHERE id = ?`, testID).Scan(&testTitle)
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("Participant is already registered for %s on this date.", testTitle)})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
			return
		}

		// Update the registration's test
		db.Exec(`UPDATE test_registrations SET test_id = ? WHERE id = ?`, testID, regID)

		// Get names for flash message
		var username string
		db.QueryRow(`SELECT u.username FROM users u JOIN test_registrations tr ON tr.user_id = u.id WHERE tr.id = ?`, regID).Scan(&username)
		var testTitle string
		db.QueryRow(`SELECT title FROM tests WHERE id = ?`, testID).Scan(&testTitle)

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s's registration to %s.", username, testTitle)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusSeeOther)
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

// RunOverview shows a single course run's overview with participant table.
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

		// Load participants enrolled in this run (exclude staff and demo-run enrollments)
		type RunParticipant struct {
			User                   models.User
			CourseUser             models.CourseUser
			UnitsDone              int
			TotalUnits             int
			TestsDone              int
			TotalTests             int
			TotalFailures          int  // total failed sittings across all tests/runs
			OpenFailures           *int // failed sittings of next test; nil if no next test
			DaysSinceLastAttended  *int // whole days since last attended test; nil = never
			HasFutureRegistration  bool // any registration with a future test date
			Status                 string
			CourseRunsCnt          int // number of non-demo runs the participant is enrolled in
			_nextTestID            int64 // internal: next test ID for summary (0 = none)
		}

		// Next-test summary: one row per course test
		type NextTestSummaryRow struct {
			Test       models.Test
			UpNext     int // participants with this test as next
			SecondPlus int // of those, have >= 1 failed sitting
		}

		rows, err := db.Query(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name,
			       cu2.id, cu2.pace, cu2.is_instructor
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			JOIN course_users cu2 ON cu2.user_id = u.id AND cu2.course_id = ?
			WHERE cre.course_run_id = ? AND cu2.is_participant = 1 AND u.is_staff = 0
			ORDER BY u.last_name, u.first_name`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		// Get totals
		var totalUnits, totalTests int
		db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&totalUnits)
		db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id = ?`, course.ID).Scan(&totalTests)

		pc := services.NewProgressCalculator(db, *course)
		var participants []RunParticipant
		for rows.Next() {
			var p RunParticipant
			if err := rows.Scan(&p.User.ID, &p.User.Email, &p.User.Username, &p.User.FirstName, &p.User.LastName,
				&p.CourseUser.ID, &p.CourseUser.Pace, &p.CourseUser.IsInstructor); err != nil {
				continue
			}
			p.TotalUnits = totalUnits
			p.TotalTests = totalTests

			// Count completed units
			db.QueryRow(`
				SELECT COUNT(*) FROM unit_progress up
				JOIN units u ON u.id = up.unit_id
				WHERE up.user_id = ? AND u.course_id = ? AND up.finished_at IS NOT NULL`,
				p.User.ID, course.ID).Scan(&p.UnitsDone)

			// Count completed tests (passed) - aggregated by test number across all runs
			// For each test, if the user has ANY pass result, count it as done
			db.QueryRow(`
				SELECT COUNT(DISTINCT t.running_number) FROM test_results tr
				JOIN test_registrations tre ON tre.id = tr.test_registration_id
				JOIN tests t ON t.id = tre.test_id
				WHERE tre.user_id = ? AND t.course_id = ? AND tr.passed = 1`,
				p.User.ID, course.ID).Scan(&p.TestsDone)

			// Total failed sittings: count of attended+failed results across all tests/runs.
			// Failing the same test twice counts as two; a test that was failed and later
			// passed still counts those failures.
			db.QueryRow(`
				SELECT COUNT(*) FROM test_results tr
				JOIN test_registrations tre ON tre.id = tr.test_registration_id
				JOIN tests t ON t.id = tre.test_id
				WHERE tre.user_id = ? AND t.course_id = ?
				  AND tr.attended = 1 AND tr.passed = 0`,
				p.User.ID, course.ID).Scan(&p.TotalFailures)

			// Course runs count: number of non-demo runs the participant is enrolled in
			db.QueryRow(`
				SELECT COUNT(*) FROM course_run_enrollments cre2
				JOIN course_runs cr ON cr.id = cre2.course_run_id
				WHERE cre2.user_id = ? AND cr.status != 'demo'`,
				p.User.ID).Scan(&p.CourseRunsCnt)

			// Next test (first test without a passing result across all runs) — needed
			// for open failures and the summary; no longer displayed as its own column.
			var nextTestID sql.NullInt64
			db.QueryRow(`
				SELECT t.id FROM tests t
				WHERE t.course_id = ?
				  AND t.id NOT IN (
					SELECT tre.test_id FROM test_registrations tre
					JOIN test_results tr ON tr.test_registration_id = tre.id
					WHERE tre.user_id = ? AND tr.passed = 1
				  )
				ORDER BY t.running_number ASC
				LIMIT 1`, course.ID, p.User.ID).Scan(&nextTestID)

			// Open failures: failed sittings of the next test.
			if nextTestID.Valid {
				var openFail int
				db.QueryRow(`
					SELECT COUNT(*) FROM test_results tr
					JOIN test_registrations tre ON tre.id = tr.test_registration_id
					WHERE tre.user_id = ? AND tre.test_id = ?
					  AND tr.attended = 1 AND tr.passed = 0`,
					p.User.ID, nextTestID.Int64).Scan(&openFail)
				p.OpenFailures = &openFail
			}

			// Days since last attended test.
			var lastAttendedAt string
			err := db.QueryRow(`
				SELECT MAX(tr.recorded_at) FROM test_results tr
				JOIN test_registrations tre ON tre.id = tr.test_registration_id
				WHERE tre.user_id = ? AND tr.attended = 1`,
				p.User.ID).Scan(&lastAttendedAt)
			if err == nil && lastAttendedAt != "" {
				attendedTime, parseErr := parseTimestamp(lastAttendedAt)
				if parseErr == nil {
					days := int(time.Since(attendedTime).Hours() / 24)
					p.DaysSinceLastAttended = &days
				}
			}

			// Has future registration: any test date still in the future.
			var futureRegCount int
			db.QueryRow(`
				SELECT COUNT(*) FROM test_registrations tre
				JOIN test_dates td ON td.id = tre.test_date_id
				WHERE tre.user_id = ? AND td.scheduled_at > datetime('now')`,
				p.User.ID).Scan(&futureRegCount)
			p.HasFutureRegistration = futureRegCount > 0

			// Store next test ID for summary computation (reused below).
			if nextTestID.Valid {
				p._nextTestID = nextTestID.Int64
			}

			// RAG status
			status, _ := pc.ParticipantStatus(p.User.ID, p.CourseUser.Pace)
			p.Status = status

			participants = append(participants, p)
		}

		// Build next-test summary: for each course test, count how many of this run's
		// participants have it as "next" and how many of those have a failed sitting.
		testsRows, err := db.Query(`
			SELECT id, course_id, running_number, title, description, after_unit_id
			FROM tests WHERE course_id = ? ORDER BY running_number ASC`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var allTests []models.Test
		for testsRows.Next() {
			var t models.Test
			testsRows.Scan(&t.ID, &t.CourseID, &t.RunningNumber, &t.Title, &t.Description, &t.AfterUnitID)
			allTests = append(allTests, t)
		}
		testsRows.Close()

		var summary []NextTestSummaryRow
		for _, t := range allTests {
			row := NextTestSummaryRow{Test: t}
			for _, p := range participants {
				if p._nextTestID == t.ID {
					row.UpNext++
					if p.OpenFailures != nil && *p.OpenFailures > 0 {
						row.SecondPlus++
					}
				}
			}
			summary = append(summary, row)
		}

		// CSV export
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="run_%d_participants.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Username", "Email", "First Name", "Last Name", "Course Runs", "Pace",
				"Units Done", "Total Units", "Tests Done", "Total Tests", "Test failures",
				"Open failures", "Days since last attended", "Registered ahead", "Status"})
			for _, p := range participants {
				openFailStr := "-"
				if p.OpenFailures != nil {
					openFailStr = strconv.Itoa(*p.OpenFailures)
				}
				daysStr := "-"
				if p.DaysSinceLastAttended != nil {
					daysStr = strconv.Itoa(*p.DaysSinceLastAttended)
				}
				regAhead := ""
				if p.HasFutureRegistration {
					regAhead = "✓"
				}
				cw.Write([]string{
					p.User.Username, p.User.Email, p.User.FirstName, p.User.LastName,
					strconv.Itoa(p.CourseRunsCnt),
					p.CourseUser.Pace,
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.TestsDone), strconv.Itoa(p.TotalTests),
					strconv.Itoa(p.TotalFailures),
					openFailStr, daysStr, regAhead,
					p.Status,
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
				"Summary":        summary,
				"ActiveRuns":     loadActiveRunsForInstructorQuiet(db, course.ID, user.ID),
			},
		})
	}
}

// RunEnrollments shows the enrollments page for a course run (GET) or handles enrolling a participant (POST).
func RunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		if err != nil || runID <= 0 {
			http.NotFound(w, r)
			return
		}

		user := MustGetUser(r)

		// POST: require instructor/staff auth
		if r.Method == http.MethodPost {
			course, _ := requireMutationAuth(w, r, db, slug, user, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments/")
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
			cuIDStr := r.FormValue("course_user_id")
			cuID, err := strconv.ParseInt(cuIDStr, 10, 64)
			if err != nil || cuID <= 0 {
				SetFlash(w, FlashMessage{Type: "error", Message: "Invalid participant selected."})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments/", http.StatusSeeOther)
				return
			}

			// Verify course_user belongs to this course and is a participant
			var targetUserID int64
			err = db.QueryRow(`SELECT user_id FROM course_users WHERE id = ? AND course_id = ? AND is_participant = 1`,
				cuID, course.ID).Scan(&targetUserID)
			if err != nil {
				SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments/", http.StatusSeeOther)
				return
			}

			// Check not already enrolled in this run
			var existing int
			db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
				targetUserID, runID).Scan(&existing)
			if existing > 0 {
				SetFlash(w, FlashMessage{Type: "error", Message: "Participant is already enrolled in this run."})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments/", http.StatusSeeOther)
				return
			}

			// Enroll
			var seq int
			db.QueryRow(`SELECT COALESCE(MAX(sequence), 0) + 1 FROM course_run_enrollments WHERE course_run_id = ?`, runID).Scan(&seq)
			db.Exec(`INSERT INTO course_run_enrollments (user_id, course_run_id, sequence) VALUES (?, ?, ?)`,
				targetUserID, runID, seq)

			// Get username for message
			var username string
			db.QueryRow(`SELECT username FROM users WHERE id = ?`, targetUserID).Scan(&username)

			SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, run.Title)})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments/", http.StatusSeeOther)
			return
		}

		// GET: allow anyone to view, but track mutation permission
		ok, course, _ := canMutate(db, slug, user.ID, user.IsStaff)
		if course == nil {
			http.NotFound(w, r)
			return
		}

		run, instructorName, err := loadCourseRunWithInstructor(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		flash := ConsumeFlash(w, r)

		cuForPage, _ := loadCourseUserForCourse(db, course.ID, user.ID)

		// Load all course runs for this course (for candidate run lists)
		type CandidateRun struct {
			ID    int64
			Title string
		}
		allRunRows, err := db.Query(`SELECT id, title FROM course_runs WHERE course_id = ? ORDER BY start_date ASC`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var allRuns []CandidateRun
		if allRunRows != nil {
			for allRunRows.Next() {
				var cr CandidateRun
				allRunRows.Scan(&cr.ID, &cr.Title)
				allRuns = append(allRuns, cr)
			}
			allRunRows.Close()
		}

		// Load enrolled participants (exclude staff-role users)
		type EnrolledParticipant struct {
			User         models.User
			CourseUser   int64       // course_users id
			Enrollment   models.CourseRunEnrollment
			CandidateRuns []CandidateRun // runs the participant is NOT enrolled in, for move control
		}
		rows, err := db.Query(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name, u.is_staff,
			       cu2.id, cre.id, cre.sequence, cre.enrolled_at
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			JOIN course_users cu2 ON cu2.user_id = u.id AND cu2.course_id = ?
			WHERE cre.course_run_id = ? AND cu2.is_participant = 1
			ORDER BY u.last_name, u.first_name`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var enrolled []EnrolledParticipant
		for rows.Next() {
			var ep EnrolledParticipant
			var enrolledAt string
			var isStaff int64
			if err := rows.Scan(&ep.User.ID, &ep.User.Email, &ep.User.Username, &ep.User.FirstName, &ep.User.LastName, &isStaff,
				&ep.CourseUser, &ep.Enrollment.ID, &ep.Enrollment.Sequence, &enrolledAt); err != nil {
				continue
			}
			// Skip staff users
			if isStaff == 1 {
				continue
			}
			ep.Enrollment.EnrolledAt, _ = time.Parse("2006-01-02 15:04:05", enrolledAt)

			// Build candidate runs (runs the user is NOT enrolled in)
			enrolledRunRows, err := db.Query(`SELECT course_run_id FROM course_run_enrollments WHERE user_id = ?`, ep.User.ID)
			if err == nil {
				enrolledRunIDs := make(map[int64]bool)
				for enrolledRunRows.Next() {
					var rid int64
					enrolledRunRows.Scan(&rid)
					enrolledRunIDs[rid] = true
				}
				enrolledRunRows.Close()
				for _, cr := range allRuns {
					if !enrolledRunIDs[cr.ID] {
						ep.CandidateRuns = append(ep.CandidateRuns, cr)
					}
				}
			}

			enrolled = append(enrolled, ep)
		}

		// Load available (not yet enrolled) participants
		type AvailableParticipant struct {
			CourseUserID int64
			User         models.User
		}
		availRows, err := db.Query(`
			SELECT cu2.id, u.id, u.email, u.username, u.first_name, u.last_name
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.course_id = ? AND cu2.is_participant = 1
			  AND cu2.user_id NOT IN (
			    SELECT cre.user_id FROM course_run_enrollments cre WHERE cre.course_run_id = ?
			  )
			ORDER BY u.username`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer availRows.Close()

		var available []AvailableParticipant
		for availRows.Next() {
			var ap AvailableParticipant
			if err := availRows.Scan(&ap.CourseUserID, &ap.User.ID, &ap.User.Email, &ap.User.Username,
				&ap.User.FirstName, &ap.User.LastName); err != nil {
				continue
			}
			available = append(available, ap)
		}

		tmpl.Render(w, "courses/run_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cuForPage,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":             run,
				"InstructorName":  instructorName,
				"Enrolled":        enrolled,
				"Available":       available,
				"CanMutate":       ok,
				"ActiveRuns":      loadActiveRunsForInstructorQuiet(db, course.ID, user.ID),
			},
		})
	}
}

// RemoveFromRun removes a participant from a course run.
func RemoveFromRun(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		if err != nil || runID <= 0 {
			http.NotFound(w, r)
			return
		}
		cuIDStr := r.PathValue("cuID")

		user := MustGetUser(r)
		referrerURL := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/enrollments/"
		course, _ := requireMutationAuth(w, r, db, slug, user, referrerURL)
		if course == nil {
			return
		}

		// Verify run belongs to this course
		var runTitle string
		err = db.QueryRow(`SELECT title FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(&runTitle)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Find the enrollment for this course_user in this run
		var targetUserID int64
		err = db.QueryRow(`
			SELECT cre.user_id FROM course_run_enrollments cre
			JOIN course_users cu2 ON cu2.user_id = cre.user_id AND cu2.course_id = ?
			WHERE cre.course_run_id = ? AND cu2.id = ?`,
			course.ID, runID, cuIDStr).Scan(&targetUserID)
		if err != nil {
			// Try interpreting cuID as user_id directly
			err = db.QueryRow(`
				SELECT cre.user_id FROM course_run_enrollments cre
				WHERE cre.course_run_id = ? AND (cre.user_id = ? OR cre.id = ?)`,
				runID, cuIDStr, cuIDStr).Scan(&targetUserID)
			if err != nil {
				SetFlash(w, FlashMessage{Type: "error", Message: "Enrollment not found."})
				http.Redirect(w, r, referrerURL, http.StatusFound)
				return
			}
		}

		// Remove the enrollment
		db.Exec(`DELETE FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`, runID, targetUserID)

		// Get username for message
		var username string
		db.QueryRow(`SELECT username FROM users WHERE id = ?`, targetUserID).Scan(&username)

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, runTitle)})
		http.Redirect(w, r, referrerURL, http.StatusFound)
	}
}

// MoveToRun moves a participant from one course run to another.
func MoveToRun(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		if err != nil || runID <= 0 {
			http.NotFound(w, r)
			return
		}
		cuIDStr := r.PathValue("cuID")

		user := MustGetUser(r)
		referrerURL := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/enrollments/"
		course, _ := requireMutationAuth(w, r, db, slug, user, referrerURL)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		targetRunIDStr := r.FormValue("target_run_id")
		targetRunID, err := strconv.ParseInt(targetRunIDStr, 10, 64)
		if err != nil || targetRunID <= 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid target run selected."})
			http.Redirect(w, r, referrerURL, http.StatusSeeOther)
			return
		}

		// Verify target run belongs to this course
		var targetRunTitle string
		err = db.QueryRow(`SELECT title FROM course_runs WHERE id = ? AND course_id = ?`, targetRunID, course.ID).Scan(&targetRunTitle)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Target run not found."})
			http.Redirect(w, r, referrerURL, http.StatusSeeOther)
			return
		}

		// Find the target user ID from course_user id or directly
		var targetUserID int64
		err = db.QueryRow(`
			SELECT cre.user_id FROM course_run_enrollments cre
			JOIN course_users cu2 ON cu2.user_id = cre.user_id AND cu2.course_id = ?
			WHERE cre.course_run_id = ? AND cu2.id = ?`,
			course.ID, runID, cuIDStr).Scan(&targetUserID)
		if err != nil {
			err = db.QueryRow(`
				SELECT cre.user_id FROM course_run_enrollments cre
				WHERE cre.course_run_id = ? AND (cre.user_id = ? OR cre.id = ?)`,
				runID, cuIDStr, cuIDStr).Scan(&targetUserID)
			if err != nil {
				SetFlash(w, FlashMessage{Type: "error", Message: "Enrollment not found."})
				http.Redirect(w, r, referrerURL, http.StatusSeeOther)
				return
			}
		}

		// Verify user is actually enrolled in source run
		var currentEnrollmentCount int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			targetUserID, runID).Scan(&currentEnrollmentCount)
		if currentEnrollmentCount == 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant is not enrolled in this run."})
			http.Redirect(w, r, referrerURL, http.StatusSeeOther)
			return
		}

		// Verify user is not already enrolled in target run
		var alreadyEnrolled int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			targetUserID, targetRunID).Scan(&alreadyEnrolled)
		if alreadyEnrolled > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant is already enrolled in the target run."})
			http.Redirect(w, r, referrerURL, http.StatusSeeOther)
			return
		}

		// Remove from source run
		db.Exec(`DELETE FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`, runID, targetUserID)

		// Enroll in target run
		var seq int
		db.QueryRow(`SELECT COALESCE(MAX(sequence), 0) + 1 FROM course_run_enrollments WHERE course_run_id = ?`, targetRunID).Scan(&seq)
		db.Exec(`INSERT INTO course_run_enrollments (user_id, course_run_id, sequence) VALUES (?, ?, ?)`,
			targetUserID, targetRunID, seq)

		// Get username for message
		var username string
		db.QueryRow(`SELECT username FROM users WHERE id = ?`, targetUserID).Scan(&username)

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s to %s.", username, targetRunTitle)})
		http.Redirect(w, r, referrerURL, http.StatusSeeOther)
	}
}

// loadActiveRunsForInstructor returns Active runs where the given user is the assigned instructor.
func loadActiveRunsForInstructor(db *sql.DB, courseID, userID int64) ([]models.CourseRun, error) {
	rows, err := db.Query(`
		SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks,
		       test_date_count, enrollment_open, semester, study_program, course_level, instructor_id, status
		FROM course_runs
		WHERE course_id = ? AND instructor_id = ? AND status = 'active'
		ORDER BY title`, courseID, userID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var runs []models.CourseRun
	for rows.Next() {
		var cr models.CourseRun
		var excludedJSON string
		if err := rows.Scan(
			&cr.ID, &cr.CourseID, &cr.Title, &cr.StartDate, &cr.EndDate,
			&cr.Weeks, &excludedJSON, &cr.TestDateCount, &cr.EnrollmentOpen,
			&cr.Semester, &cr.StudyProgram, &cr.CourseLevel,
			&cr.InstructorID, &cr.Status,
		); err != nil {
			continue
		}
		json.Unmarshal([]byte(excludedJSON), &cr.ExcludedWeeks)
		runs = append(runs, cr)
	}
	return runs, rows.Err()
}

// loadActiveRunsForInstructorQuiet loads active runs for the sidebar, ignoring errors.
func loadActiveRunsForInstructorQuiet(db *sql.DB, courseID, userID int64) []models.CourseRun {
	runs, _ := loadActiveRunsForInstructor(db, courseID, userID)
	return runs
}

// parseTimestamp tries multiple datetime formats that SQLite may return.
func parseTimestamp(s string) (time.Time, error) {
	formats := []string{
		"2006-01-02 15:04:05",
		time.RFC3339,
	}
	for _, f := range formats {
		if t, err := time.Parse(f, s); err == nil {
			return t, nil
		}
	}
	return time.Time{}, fmt.Errorf("unrecognized timestamp format: %q", s)
}

// ---- Student Detail Page (read-only) ----

type studentUnitProgress struct {
	Unit       models.Unit
	FinishedAt *time.Time
	StartedAt  *time.Time
	IsFinished bool
}

type studentTestSitting struct {
	Test           models.Test
	TestDate       string // formatted date
	RegisteredAt   string // formatted date
	Result         *models.TestResult // nil = awaiting result
}

// StudentDetail shows a read-only detail page for a single student.
func StudentDetail(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		studentIDStr := r.PathValue("id")
		studentID, err := strconv.ParseInt(studentIDStr, 10, 64)
		if err != nil || studentID <= 0 {
			http.NotFound(w, r)
			return
		}
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Load student user record
		var student models.User
		err = db.QueryRow(`
			SELECT id, email, username, password, first_name, last_name,
			       is_staff, is_superuser, is_active, date_joined
			FROM users WHERE id = ?`, studentID).Scan(
			&student.ID, &student.Email, &student.Username, &student.Password,
			&student.FirstName, &student.LastName, &student.IsStaff, &student.IsSuperuser,
			&student.IsActive, &student.DateJoined,
		)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Verify student is a participant of this course
		var cuRecord models.CourseUser
		err = db.QueryRow(`
			SELECT id, user_id, course_id, is_participant, is_instructor, pace, granted_at, updated_at
			FROM course_users WHERE user_id = ? AND course_id = ?`,
			studentID, course.ID).Scan(
			&cuRecord.ID, &cuRecord.UserID, &cuRecord.CourseID, &cuRecord.IsParticipant,
			&cuRecord.IsInstructor, &cuRecord.Pace, &cuRecord.GrantedAt, &cuRecord.UpdatedAt,
		)
		if err != nil || !cuRecord.IsParticipant {
			http.NotFound(w, r)
			return
		}

		// ---- Statistics ----
		var totalUnits, totalTests int
		db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&totalUnits)
		db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id = ?`, course.ID).Scan(&totalTests)

		// Units done
		var unitsDone int
		db.QueryRow(`
			SELECT COUNT(*) FROM unit_progress up
			JOIN units u ON u.id = up.unit_id
			WHERE up.user_id = ? AND u.course_id = ? AND up.finished_at IS NOT NULL`,
			studentID, course.ID).Scan(&unitsDone)

		// Tests done (passed)
		var testsDone int
		db.QueryRow(`
			SELECT COUNT(DISTINCT t.running_number) FROM test_results tr
			JOIN test_registrations tre ON tre.id = tr.test_registration_id
			JOIN tests t ON t.id = tre.test_id
			WHERE tre.user_id = ? AND t.course_id = ? AND tr.passed = 1`,
			studentID, course.ID).Scan(&testsDone)

		// Total failures
		var totalFailures int
		db.QueryRow(`
			SELECT COUNT(*) FROM test_results tr
			JOIN test_registrations tre ON tre.id = tr.test_registration_id
			JOIN tests t ON t.id = tre.test_id
			WHERE tre.user_id = ? AND t.course_id = ?
			  AND tr.attended = 1 AND tr.passed = 0`,
			studentID, course.ID).Scan(&totalFailures)

		// Course runs count (non-demo)
		var courseRunsCnt int
		db.QueryRow(`
			SELECT COUNT(*) FROM course_run_enrollments cre2
			JOIN course_runs cr ON cr.id = cre2.course_run_id
			WHERE cre2.user_id = ? AND cr.status != 'demo'`,
			studentID).Scan(&courseRunsCnt)

		// Open failures
		var nextTestID sql.NullInt64
		db.QueryRow(`
			SELECT t.id FROM tests t
			WHERE t.course_id = ?
			  AND t.id NOT IN (
				SELECT tre.test_id FROM test_registrations tre
				JOIN test_results tr ON tr.test_registration_id = tre.id
				WHERE tre.user_id = ? AND tr.passed = 1
			  )
			ORDER BY t.running_number ASC
			LIMIT 1`, course.ID, studentID).Scan(&nextTestID)

		var openFailures *int
		var nextTestTitle string
		if nextTestID.Valid {
			var of int
			db.QueryRow(`
				SELECT COUNT(*) FROM test_results tr
				JOIN test_registrations tre ON tre.id = tr.test_registration_id
				WHERE tre.user_id = ? AND tre.test_id = ?
				  AND tr.attended = 1 AND tr.passed = 0`,
				studentID, nextTestID.Int64).Scan(&of)
			openFailures = &of

			db.QueryRow(`SELECT title FROM tests WHERE id = ?`, nextTestID.Int64).Scan(&nextTestTitle)
		}

		// Days since last attended
		var daysSinceLastAttended *int
		var lastAttendedAt string
		err = db.QueryRow(`
			SELECT MAX(tr.recorded_at) FROM test_results tr
			JOIN test_registrations tre ON tre.id = tr.test_registration_id
			WHERE tre.user_id = ? AND tr.attended = 1`,
			studentID).Scan(&lastAttendedAt)
		if err == nil && lastAttendedAt != "" {
			attendedTime, parseErr := parseTimestamp(lastAttendedAt)
			if parseErr == nil {
				days := int(time.Since(attendedTime).Hours() / 24)
				daysSinceLastAttended = &days
			}
		}

		// Has future registration
		var hasFutureRegistration bool
		var futureRegCount int
		db.QueryRow(`
			SELECT COUNT(*) FROM test_registrations tre
			JOIN test_dates td ON td.id = tre.test_date_id
			WHERE tre.user_id = ? AND td.scheduled_at > datetime('now')`,
			studentID).Scan(&futureRegCount)
		hasFutureRegistration = futureRegCount > 0

		// RAG status
		pc := services.NewProgressCalculator(db, *course)
		status, _ := pc.ParticipantStatus(studentID, cuRecord.Pace)

		// ---- Course runs enrolled in ----
		type EnrolledRun struct {
			Run      models.CourseRun
			Sequence int
		}
		runRows, err := db.Query(`
			SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date,
			       cr.weeks, cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
			       cr.semester, cr.study_program, cr.course_level, cr.instructor_id, cr.status,
			       cre.sequence
			FROM course_run_enrollments cre
			JOIN course_runs cr ON cr.id = cre.course_run_id
			WHERE cre.user_id = ? AND cr.course_id = ?
			ORDER BY cr.start_date ASC, cre.sequence ASC`, studentID, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var enrolledRuns []EnrolledRun
		for runRows.Next() {
			var er EnrolledRun
			var excludedJSON string
			runRows.Scan(
				&er.Run.ID, &er.Run.CourseID, &er.Run.Title, &er.Run.StartDate, &er.Run.EndDate,
				&er.Run.Weeks, &excludedJSON, &er.Run.TestDateCount, &er.Run.EnrollmentOpen,
				&er.Run.Semester, &er.Run.StudyProgram, &er.Run.CourseLevel,
				&er.Run.InstructorID, &er.Run.Status,
				&er.Sequence,
			)
			json.Unmarshal([]byte(excludedJSON), &er.Run.ExcludedWeeks)
			enrolledRuns = append(enrolledRuns, er)
		}
		runRows.Close()

		// ---- Unit progress ----
		unitRows, err := db.Query(`
			SELECT u.id, u.course_id, u.running_number, u.title,
			       up.finished_at, up.started_at
			FROM units u
			LEFT JOIN unit_progress up ON up.unit_id = u.id AND up.user_id = ?
			WHERE u.course_id = ?
			  AND (up.finished_at IS NOT NULL OR up.started_at IS NOT NULL)
			ORDER BY u.running_number ASC`, studentID, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var unitProgress []studentUnitProgress
		for unitRows.Next() {
			var up studentUnitProgress
			unitRows.Scan(&up.Unit.ID, &up.Unit.CourseID, &up.Unit.RunningNumber, &up.Unit.Title,
				&up.FinishedAt, &up.StartedAt)
			up.IsFinished = up.FinishedAt != nil
			unitProgress = append(unitProgress, up)
		}
		unitRows.Close()

		// ---- Test history (all registrations) ----
		sittingRows, err := db.Query(`
			SELECT tr.id, tr.user_id, t.id, t.running_number, t.title,
			       td.scheduled_at, tr.registered_at,
			       res.id, res.attended, res.score, res.passed, res.notes
			FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			JOIN test_dates td ON td.id = tr.test_date_id
			LEFT JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.user_id = ? AND t.course_id = ?
			ORDER BY td.scheduled_at ASC, t.running_number ASC, tr.registered_at ASC`,
			studentID, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var sittings []studentTestSitting
		for sittingRows.Next() {
			var s studentTestSitting
			var regID int64
			var scheduledAt, registeredAt string
			var resID, resAttended, resPassed sql.NullInt64
			var resScore sql.NullFloat64
			var resNotes sql.NullString

			sittingRows.Scan(&regID, &s.Test.CourseID, &s.Test.ID, &s.Test.RunningNumber, &s.Test.Title,
				&scheduledAt, &registeredAt,
				&resID, &resAttended, &resScore, &resPassed, &resNotes)

			s.TestDate = formatDateStr(scheduledAt)
			s.RegisteredAt = formatDateStr(registeredAt)

			if resID.Valid {
				result := &models.TestResult{
					ID:                 resID.Int64,
					TestRegistrationID: regID,
				}
				if resAttended.Valid {
					result.Attended = resAttended.Int64 == 1
				}
				if resScore.Valid {
					sc := resScore.Float64
					result.Score = &sc
				}
				if resPassed.Valid {
					p := resPassed.Int64 == 1
					result.Passed = &p
				}
				if resNotes.Valid {
					result.Notes = resNotes.String
				}
				s.Result = result
			}

			sittings = append(sittings, s)
		}
		sittingRows.Close()

		// Compute pace label
		paceLabel := cuRecord.Pace

		tmpl.Render(w, "courses/student_detail.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Student":                student,
				"StudentCourseUser":      cuRecord,
				"Pace":                   paceLabel,
				"Status":                 status,
				"CourseRunsCnt":          courseRunsCnt,
				"UnitsDone":              unitsDone,
				"TotalUnits":             totalUnits,
				"TestsDone":              testsDone,
				"TotalTests":             totalTests,
				"TotalFailures":          totalFailures,
				"OpenFailures":           openFailures,
				"DaysSinceLastAttended":  daysSinceLastAttended,
				"HasFutureRegistration":  hasFutureRegistration,
				"NextTestTitle":          nextTestTitle,
				"EnrolledRuns":           enrolledRuns,
				"UnitProgress":           unitProgress,
				"TestSittings":           sittings,
				"ActiveRuns":             loadActiveRunsForInstructorQuiet(db, course.ID, user.ID),
			},
		})
	}
}

func formatDateStr(s string) string {
	t, err := time.Parse("2006-01-02 15:04:05", s)
	if err != nil {
		t, err = time.Parse(time.RFC3339, s)
	}
	if err != nil {
		return s
	}
	return t.Format("02.01.2006 15:04")
}
