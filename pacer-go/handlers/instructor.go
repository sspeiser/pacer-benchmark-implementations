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

// canManageEnrollments reports whether the user may create or edit a course
// run, or enroll, move or remove a participant on any of its runs: any
// instructor of the course, or any staff user.
func canManageEnrollments(user *models.User, cu *models.CourseUser) bool {
	return user.IsStaff || (cu != nil && cu.IsInstructor)
}

// permissionDeniedMessage is shown, both on arrival and after a refused
// attempt, to a non-instructor who reaches enrollment-management controls.
const permissionDeniedMessage = "Only instructors can change enrollments."

// requireInstructorOrStaff behaves like requireInstructor but also admits
// staff users regardless of their per-course instructor flag.
func requireInstructorOrStaff(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser) {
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

// semesterRe matches the required semester format, e.g. 2026-WS or 2026-SS.
var semesterRe = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

// instructorCandidate is an option in the run's Instructor select: every
// staff user together with every instructor of the course (Requirement 6).
type instructorCandidate struct {
	ID       int64
	Username string
}

// loadInstructorCandidates returns every staff user together with every
// instructor of the course. currentInstructorID (0 if none) is always
// included, even if that user is neither staff nor a course instructor.
func loadInstructorCandidates(db *sql.DB, courseID, currentInstructorID int64) ([]instructorCandidate, error) {
	rows, err := db.Query(`
		SELECT DISTINCT u.id, u.username FROM users u
		WHERE u.is_staff = 1
		   OR u.id IN (SELECT user_id FROM course_users WHERE course_id = ? AND is_instructor = 1)
		   OR u.id = ?
		ORDER BY u.username ASC`, courseID, currentInstructorID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var candidates []instructorCandidate
	for rows.Next() {
		var c instructorCandidate
		if err := rows.Scan(&c.ID, &c.Username); err != nil {
			return nil, err
		}
		candidates = append(candidates, c)
	}
	return candidates, rows.Err()
}

// loadCourseRun loads a single course run by id, scoped to the course.
func loadCourseRun(db *sql.DB, runID, courseID int64) (*models.CourseRun, error) {
	var run models.CourseRun
	var excludedJSON string
	var semester, studyProgram, courseLevel sql.NullString
	var instructorID sql.NullInt64
	err := db.QueryRow(`
		SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open,
		       semester, study_program, course_level, instructor_id, status
		FROM course_runs WHERE id = ? AND course_id = ?`, runID, courseID).Scan(
		&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.EndDate,
		&run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
		&semester, &studyProgram, &courseLevel, &instructorID, &run.Status,
	)
	if err != nil {
		return nil, err
	}
	json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
	if semester.Valid {
		run.Semester = &semester.String
	}
	if studyProgram.Valid {
		run.StudyProgram = &studyProgram.String
	}
	if courseLevel.Valid {
		run.CourseLevel = &courseLevel.String
	}
	if instructorID.Valid {
		run.InstructorID = &instructorID.Int64
	}
	return &run, nil
}

// excludedWeeksText renders a run's excluded weeks as a comma-separated list
// for display in a text input.
func excludedWeeksText(weeks models.ExcludedWeeks) string {
	parts := make([]string, len(weeks))
	for i, w := range weeks {
		parts[i] = strconv.Itoa(w)
	}
	return strings.Join(parts, ", ")
}

// parseExcludedWeeksJSON parses a comma-separated list of week numbers into
// the JSON array format course_runs.excluded_weeks is stored as.
func parseExcludedWeeksJSON(s string) string {
	var weeks []int
	for _, p := range splitComma(s) {
		if n, err := strconv.Atoi(p); err == nil {
			weeks = append(weeks, n)
		}
	}
	data, _ := json.Marshal(weeks)
	return string(data)
}

// courseRunFormData is the parsed, validated content of the create/edit form.
type courseRunFormData struct {
	Title         string
	Semester      *string
	StudyProgram  *string
	CourseLevel   *string
	InstructorID  *int64
	Status        string
	StartDate     string
	EndDate       string
	Weeks         int
	ExcludedWeeks string
	TestDateCount int
}

// parseCourseRunForm parses and validates the course run create/edit form.
// On validation failure it returns the message to flash to the user.
func parseCourseRunForm(r *http.Request) (courseRunFormData, string, bool) {
	if err := r.ParseForm(); err != nil {
		return courseRunFormData{}, "Invalid form submission.", false
	}

	status := r.FormValue("status")
	if status != models.CourseRunStatusActive && status != models.CourseRunStatusCompleted && status != models.CourseRunStatusDemo {
		status = models.CourseRunStatusActive
	}

	semester := strings.TrimSpace(r.FormValue("semester"))
	if semester != "" && status != models.CourseRunStatusDemo && !semesterRe.MatchString(semester) {
		return courseRunFormData{}, "Semester must look like 2026-WS or 2026-SS.", false
	}
	var semesterPtr *string
	if semester != "" {
		semesterPtr = &semester
	}

	studyProgram := r.FormValue("study_program")
	var studyProgramPtr *string
	if studyProgram != "" {
		studyProgramPtr = &studyProgram
	}

	courseLevel := r.FormValue("course_level")
	var courseLevelPtr *string
	if courseLevel != "" {
		courseLevelPtr = &courseLevel
	}

	var instructorIDPtr *int64
	if instrStr := r.FormValue("instructor"); instrStr != "" {
		if id, err := strconv.ParseInt(instrStr, 10, 64); err == nil {
			instructorIDPtr = &id
		}
	}

	weeks, err := strconv.Atoi(r.FormValue("weeks"))
	if err != nil || weeks <= 0 {
		weeks = 12
	}

	testDateCount, err := strconv.Atoi(r.FormValue("test_date_count"))
	if err != nil || testDateCount <= 0 {
		testDateCount = 6
	}

	return courseRunFormData{
		Title:         r.FormValue("title"),
		Semester:      semesterPtr,
		StudyProgram:  studyProgramPtr,
		CourseLevel:   courseLevelPtr,
		InstructorID:  instructorIDPtr,
		Status:        status,
		StartDate:     r.FormValue("start_date"),
		EndDate:       r.FormValue("end_date"),
		Weeks:         weeks,
		ExcludedWeeks: parseExcludedWeeksJSON(r.FormValue("excluded_weeks")),
		TestDateCount: testDateCount,
	}, "", true
}

// ManageCourseRuns shows the course runs list: every run of the course by
// default, narrowed by an optional status filter and instructor scope.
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
		scope := r.URL.Query().Get("scope")

		query := `
			SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date, cr.weeks, cr.excluded_weeks,
			       cr.test_date_count, cr.enrollment_open,
			       cr.semester, cr.study_program, cr.course_level, cr.instructor_id, cr.status,
			       u.username,
			       (SELECT COUNT(*) FROM test_dates td WHERE td.course_run_id = cr.id),
			       (SELECT COUNT(*) FROM course_run_enrollments e
			          JOIN users eu ON eu.id = e.user_id AND eu.is_staff = 0
			        WHERE e.course_run_id = cr.id)
			FROM course_runs cr
			LEFT JOIN users u ON u.id = cr.instructor_id
			WHERE cr.course_id = ?`
		args := []any{course.ID}

		if statusFilter == models.CourseRunStatusActive || statusFilter == models.CourseRunStatusCompleted || statusFilter == models.CourseRunStatusDemo {
			query += ` AND cr.status = ?`
			args = append(args, statusFilter)
		}
		if scope == "mine" {
			query += ` AND cr.instructor_id = ?`
			args = append(args, user.ID)
		}
		query += ` ORDER BY cr.semester DESC, cr.study_program ASC, cr.course_level ASC`

		rows, err := db.Query(query, args...)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type RunItem struct {
			Run            models.CourseRun
			InstructorName sql.NullString
			TestDateCount  int
			EnrolledCount  int
		}
		var runItems []RunItem
		for rows.Next() {
			var item RunItem
			var excludedJSON string
			var semester, studyProgram, courseLevel sql.NullString
			var instructorID sql.NullInt64
			if err := rows.Scan(
				&item.Run.ID, &item.Run.CourseID, &item.Run.Title, &item.Run.StartDate, &item.Run.EndDate,
				&item.Run.Weeks, &excludedJSON, &item.Run.TestDateCount, &item.Run.EnrollmentOpen,
				&semester, &studyProgram, &courseLevel, &instructorID, &item.Run.Status,
				&item.InstructorName,
				&item.TestDateCount, &item.EnrolledCount,
			); err != nil {
				continue
			}
			json.Unmarshal([]byte(excludedJSON), &item.Run.ExcludedWeeks)
			if semester.Valid {
				item.Run.Semester = &semester.String
			}
			if studyProgram.Valid {
				item.Run.StudyProgram = &studyProgram.String
			}
			if courseLevel.Valid {
				item.Run.CourseLevel = &courseLevel.String
			}
			if instructorID.Valid {
				item.Run.InstructorID = &instructorID.Int64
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
			},
		})
	}
}

// CourseRunNew shows the create-course-run form.
func CourseRunNew(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}

		candidates, err := loadInstructorCandidates(db, course.ID, 0)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		tmpl.Render(w, "courses/course_run_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Heading":       "Create course run",
				"FormAction":    "/courses/" + slug + "/instructor/courseruns/new/",
				"Candidates":    candidates,
				"Run":           models.CourseRun{Weeks: 12, TestDateCount: 6, Status: models.CourseRunStatusActive},
				"ExcludedWeeks": "",
			},
		})
	}
}

// CourseRunCreate handles submission of the create-course-run form.
func CourseRunCreate(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		course, _ := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}

		data, errMsg, ok := parseCourseRunForm(r)
		if !ok {
			SetFlash(w, FlashMessage{Type: "error", Message: errMsg})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new/", http.StatusFound)
			return
		}

		_, err := db.Exec(`
			INSERT INTO course_runs (course_id, title, start_date, end_date, weeks, excluded_weeks, test_date_count,
			                          enrollment_open, semester, study_program, course_level, instructor_id, status)
			VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)`,
			course.ID, data.Title, data.StartDate, data.EndDate, data.Weeks, data.ExcludedWeeks, data.TestDateCount,
			data.Semester, data.StudyProgram, data.CourseLevel, data.InstructorID, data.Status)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not create course run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new/", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
	}
}

// CourseRunEdit shows the edit-course-run form.
func CourseRunEdit(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		var currentInstructorID int64
		if run.InstructorID != nil {
			currentInstructorID = *run.InstructorID
		}
		candidates, err := loadInstructorCandidates(db, course.ID, currentInstructorID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		tmpl.Render(w, "courses/course_run_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Heading":       "Edit course run",
				"FormAction":    "/courses/" + slug + "/instructor/courseruns/" + strconv.FormatInt(runID, 10) + "/edit/",
				"Candidates":    candidates,
				"Run":           *run,
				"ExcludedWeeks": excludedWeeksText(run.ExcludedWeeks),
			},
		})
	}
}

// CourseRunUpdate handles submission of the edit-course-run form.
func CourseRunUpdate(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)

		course, _ := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}

		editPath := "/courses/" + slug + "/instructor/courseruns/" + strconv.FormatInt(runID, 10) + "/edit/"

		data, errMsg, ok := parseCourseRunForm(r)
		if !ok {
			SetFlash(w, FlashMessage{Type: "error", Message: errMsg})
			http.Redirect(w, r, editPath, http.StatusFound)
			return
		}

		result, err := db.Exec(`
			UPDATE course_runs SET
				title = ?, start_date = ?, end_date = ?, weeks = ?, excluded_weeks = ?, test_date_count = ?,
				semester = ?, study_program = ?, course_level = ?, instructor_id = ?, status = ?
			WHERE id = ? AND course_id = ?`,
			data.Title, data.StartDate, data.EndDate, data.Weeks, data.ExcludedWeeks, data.TestDateCount,
			data.Semester, data.StudyProgram, data.CourseLevel, data.InstructorID, data.Status,
			runID, course.ID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not update course run."})
			http.Redirect(w, r, editPath, http.StatusFound)
			return
		}
		if rows, _ := result.RowsAffected(); rows == 0 {
			http.NotFound(w, r)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
	}
}

// runParticipantRow bundles a run participant with their progress figures
// for the course-run overview table.
type runParticipantRow struct {
	User            models.User
	CourseRunCount  int
	UnitsDone       int
	TotalUnits      int
	TestsPassed     int
	TotalTests      int
	Failed          int // total failed sittings across the participant's whole history
	NextUnit        string
	NextTest        string
	NextTestID      int64
	HasNextTest     bool // false once every test has been passed
	OpenFailures    int  // failed sittings of NextTest; meaningful only if HasNextTest
	HasAttended     bool // false if the participant has never attended a test
	DaysSinceLast   int  // whole days since last attended; meaningful only if HasAttended
	RegisteredAhead bool // has a registration for a test date still in the future
	Status          string
}

// historicalTestStats bundles whole-history test figures for a participant
// (course-run-overview Requirements 1-4), computed across every non-Demo run
// they are or were enrolled in.
type historicalTestStats struct {
	TotalFailures   int
	FailuresByTest  map[int64]int
	LastAttended    *time.Time
	RegisteredAhead bool
}

// loadHistoricalTestStats loads every test registration the participant has
// ever made in the course (across all of their non-Demo runs, consistent
// with the course-run-count figure on this page) and derives total failed
// sittings, failed sittings per test, the most recent attended test date,
// and whether any registration is for a still-upcoming date.
func loadHistoricalTestStats(db *sql.DB, courseID, userID int64) (*historicalTestStats, error) {
	stats := &historicalTestStats{FailuresByTest: make(map[int64]int)}
	now := time.Now()

	rows, err := db.Query(`
		SELECT tr.test_id, td.scheduled_at, res.attended, res.passed
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		JOIN test_dates td ON td.id = tr.test_date_id
		JOIN course_runs cr ON cr.id = td.course_run_id AND cr.status != ?
		LEFT JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND t.course_id = ?`,
		models.CourseRunStatusDemo, userID, courseID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	for rows.Next() {
		var testID int64
		var scheduledAt time.Time
		var attended, passed sql.NullBool
		if err := rows.Scan(&testID, &scheduledAt, &attended, &passed); err != nil {
			return nil, err
		}
		if scheduledAt.After(now) {
			stats.RegisteredAhead = true
		}
		if attended.Valid && attended.Bool {
			if stats.LastAttended == nil || scheduledAt.After(*stats.LastAttended) {
				t := scheduledAt
				stats.LastAttended = &t
			}
			if passed.Valid && !passed.Bool {
				stats.TotalFailures++
				stats.FailuresByTest[testID]++
			}
		}
	}
	return stats, rows.Err()
}

// loadRunParticipants computes the overview/CSV participant rows for the
// participants enrolled in a single course run. Staff-role users and
// Demo-run enrollments never contribute to these figures (Requirement 6).
func loadRunParticipants(db *sql.DB, course *models.Course, runID int64) ([]runParticipantRow, error) {
	rows, err := db.Query(`
		SELECT u.id, u.email, u.username, u.first_name, u.last_name, cu.pace
		FROM course_run_enrollments cre
		JOIN users u ON u.id = cre.user_id AND u.is_staff = 0
		JOIN course_users cu ON cu.user_id = cre.user_id AND cu.course_id = ?
		WHERE cre.course_run_id = ?
		ORDER BY u.username ASC`, course.ID, runID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	type enrolledUser struct {
		user models.User
		pace string
	}
	var enrolled []enrolledUser
	for rows.Next() {
		var eu enrolledUser
		if err := rows.Scan(&eu.user.ID, &eu.user.Email, &eu.user.Username, &eu.user.FirstName, &eu.user.LastName, &eu.pace); err != nil {
			return nil, err
		}
		enrolled = append(enrolled, eu)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}

	pc := services.NewProgressCalculator(db, *course)
	var participants []runParticipantRow
	for _, eu := range enrolled {
		row := runParticipantRow{User: eu.user}

		db.QueryRow(`
			SELECT COUNT(*) FROM course_run_enrollments cre2
			JOIN course_runs cr2 ON cr2.id = cre2.course_run_id
			WHERE cre2.user_id = ? AND cr2.course_id = ? AND cr2.status != ?`,
			eu.user.ID, course.ID, models.CourseRunStatusDemo).Scan(&row.CourseRunCount)

		units, err := pc.ComputeUnitsWithStatus(eu.user.ID, eu.pace)
		if err != nil {
			return nil, err
		}
		row.TotalUnits = len(units)
		for _, u := range units {
			if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
				row.UnitsDone++
			} else if row.NextUnit == "" {
				row.NextUnit = u.Unit.Title
			}
		}

		tests, err := pc.ComputeTestsWithStatus(eu.user.ID, eu.pace)
		if err != nil {
			return nil, err
		}
		row.TotalTests = len(tests)
		for _, t := range tests {
			if t.Status == services.StatusPassedOnTime || t.Status == services.StatusPassedLate {
				row.TestsPassed++
			}
		}

		nextTest, err := nextNotYetPassedTest(db, course.ID, eu.user.ID)
		if err != nil {
			return nil, err
		}

		stats, err := loadHistoricalTestStats(db, course.ID, eu.user.ID)
		if err != nil {
			return nil, err
		}
		row.Failed = stats.TotalFailures
		row.RegisteredAhead = stats.RegisteredAhead
		if stats.LastAttended != nil {
			row.HasAttended = true
			row.DaysSinceLast = int(time.Since(*stats.LastAttended).Hours() / 24)
		}
		if nextTest != nil {
			row.NextTest = nextTest.Title
			row.NextTestID = nextTest.ID
			row.HasNextTest = true
			row.OpenFailures = stats.FailuresByTest[nextTest.ID]
		}

		status, err := pc.ParticipantStatus(eu.user.ID, eu.pace)
		if err != nil {
			return nil, err
		}
		row.Status = status

		participants = append(participants, row)
	}
	return participants, nil
}

// testSummaryRow bundles a course test with how many of a run's
// participants are heading into it next, and how many of those are on a
// second-or-later try (course-run-overview Requirement 6).
type testSummaryRow struct {
	Test       models.Test
	UpNext     int
	SecondPlus int
}

// buildNextTestSummary tallies, for each test of the course, how many of the
// given run participants have that test as their next test, and how many of
// those have at least one failed sitting of it already.
func buildNextTestSummary(db *sql.DB, courseID int64, participants []runParticipantRow) ([]testSummaryRow, error) {
	tests, err := loadCourseTests(db, courseID)
	if err != nil {
		return nil, err
	}

	summary := make([]testSummaryRow, len(tests))
	index := make(map[int64]int, len(tests))
	for i, t := range tests {
		summary[i] = testSummaryRow{Test: t}
		index[t.ID] = i
	}

	for _, p := range participants {
		if p.NextTestID == 0 {
			continue
		}
		i, ok := index[p.NextTestID]
		if !ok {
			continue
		}
		summary[i].UpNext++
		if p.OpenFailures > 0 {
			summary[i].SecondPlus++
		}
	}
	return summary, nil
}

// CourseRunOverview shows a single course run's own overview: its identity,
// status, links to its schedule/test dates/enrollments, and exactly the
// participants enrolled in this run (not the whole course's roster).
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

		var instructorName sql.NullString
		if run.InstructorID != nil {
			db.QueryRow(`SELECT username FROM users WHERE id = ?`, *run.InstructorID).Scan(&instructorName)
		}

		participants, err := loadRunParticipants(db, course, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		testSummary, err := buildNextTestSummary(db, course.ID, participants)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="course_run_%d_overview.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Username", "Email", "Units Done", "Total Units", "Tests Passed", "Total Tests", "Failed", "Next Unit", "Next Test", "Status"})
			for _, p := range participants {
				cw.Write([]string{
					p.User.Username, p.User.Email,
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.TestsPassed), strconv.Itoa(p.TotalTests),
					strconv.Itoa(p.Failed), p.NextUnit, p.NextTest, p.Status,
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
				"Run":            *run,
				"InstructorName": instructorName,
				"Participants":   participants,
				"TestSummary":    testSummary,
			},
		})
	}
}

// studentRunRow bundles a course run the student is or was enrolled in with
// their sequence in it, for the student detail page's "Course runs" list.
type studentRunRow struct {
	Run      models.CourseRun
	Sequence int
}

// loadStudentCourseRuns returns every non-Demo run of the course the student
// is enrolled in, ordered by sequence, consistent with the course-run-count
// figure shown elsewhere on the page.
func loadStudentCourseRuns(db *sql.DB, courseID, userID int64) ([]studentRunRow, error) {
	rows, err := db.Query(`
		SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date, cr.status, cre.sequence
		FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != ?
		ORDER BY cre.sequence ASC`, userID, courseID, models.CourseRunStatusDemo)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var runs []studentRunRow
	for rows.Next() {
		var r studentRunRow
		if err := rows.Scan(&r.Run.ID, &r.Run.CourseID, &r.Run.Title, &r.Run.StartDate, &r.Run.EndDate, &r.Run.Status, &r.Sequence); err != nil {
			return nil, err
		}
		runs = append(runs, r)
	}
	return runs, rows.Err()
}

// finishedUnitRow and inProgressUnitRow identify a unit by number and title
// for the student detail page's "Unit progress" section.
type finishedUnitRow struct {
	Number     int
	Title      string
	FinishedAt time.Time
}

type inProgressUnitRow struct {
	Number int
	Title  string
}

// testSittingRow bundles one test registration with its recorded result, if
// any, for the student detail page's "Test history" section. Score, Attended
// and Passed are the raw recorded facts, not a derived status.
type testSittingRow struct {
	TestNumber int
	TestTitle  string
	TestDate   time.Time
	HasResult  bool
	Attended   bool
	Score      *float64
	Passed     *bool
	Notes      string
}

// loadStudentTestHistory returns every test registration the student has
// ever made in the course (across all of their non-Demo runs), one entry
// per registration, together with its result if one has been recorded.
func loadStudentTestHistory(db *sql.DB, courseID, userID int64) ([]testSittingRow, error) {
	rows, err := db.Query(`
		SELECT t.running_number, t.title, td.scheduled_at,
		       res.id, res.attended, res.score, res.passed, res.notes
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		JOIN test_dates td ON td.id = tr.test_date_id
		JOIN course_runs cr ON cr.id = td.course_run_id AND cr.status != ?
		LEFT JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND t.course_id = ?
		ORDER BY td.scheduled_at ASC, t.running_number ASC`,
		models.CourseRunStatusDemo, userID, courseID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var history []testSittingRow
	for rows.Next() {
		var row testSittingRow
		var resID sql.NullInt64
		var attended sql.NullBool
		var score sql.NullFloat64
		var passed sql.NullBool
		var notes sql.NullString
		if err := rows.Scan(&row.TestNumber, &row.TestTitle, &row.TestDate,
			&resID, &attended, &score, &passed, &notes); err != nil {
			return nil, err
		}
		if resID.Valid {
			row.HasResult = true
			row.Attended = attended.Bool
			if score.Valid {
				s := score.Float64
				row.Score = &s
			}
			if row.Attended && passed.Valid {
				p := passed.Bool
				row.Passed = &p
			}
			if notes.Valid {
				row.Notes = notes.String
			}
		}
		history = append(history, row)
	}
	return history, rows.Err()
}

// StudentDetail shows a read-only, whole-history view of a single student
// in the course: the same headline figures the run overview shows for them,
// the course runs they are enrolled in, their unit progress and their
// complete test history. It changes nothing.
func StudentDetail(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		studentID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		var student models.User
		var pace string
		err := db.QueryRow(`
			SELECT u.id, u.email, u.username, cu2.pace
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.user_id = ? AND cu2.course_id = ? AND cu2.is_participant = 1`,
			studentID, course.ID).Scan(&student.ID, &student.Email, &student.Username, &pace)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		var courseRunCount int
		db.QueryRow(`
			SELECT COUNT(*) FROM course_run_enrollments cre
			JOIN course_runs cr ON cr.id = cre.course_run_id
			WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != ?`,
			student.ID, course.ID, models.CourseRunStatusDemo).Scan(&courseRunCount)

		pc := services.NewProgressCalculator(db, *course)
		units, err := pc.ComputeUnitsWithStatus(student.ID, pace)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		var unitsDone int
		var finishedUnits []finishedUnitRow
		var inProgressUnits []inProgressUnitRow
		for _, u := range units {
			switch {
			case u.Progress != nil && u.Progress.FinishedAt != nil:
				unitsDone++
				finishedUnits = append(finishedUnits, finishedUnitRow{
					Number: u.Unit.RunningNumber, Title: u.Unit.Title, FinishedAt: *u.Progress.FinishedAt,
				})
			case u.Progress != nil && u.Progress.StartedAt != nil:
				inProgressUnits = append(inProgressUnits, inProgressUnitRow{
					Number: u.Unit.RunningNumber, Title: u.Unit.Title,
				})
			}
		}

		tests, err := pc.ComputeTestsWithStatus(student.ID, pace)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var testsPassed int
		for _, t := range tests {
			if t.Status == services.StatusPassedOnTime || t.Status == services.StatusPassedLate {
				testsPassed++
			}
		}

		nextTest, err := nextNotYetPassedTest(db, course.ID, student.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		stats, err := loadHistoricalTestStats(db, course.ID, student.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		var hasNextTest bool
		var nextTestTitle string
		var openFailures int
		if nextTest != nil {
			hasNextTest = true
			nextTestTitle = nextTest.Title
			openFailures = stats.FailuresByTest[nextTest.ID]
		}

		var hasAttended bool
		var daysSinceLast int
		if stats.LastAttended != nil {
			hasAttended = true
			daysSinceLast = int(time.Since(*stats.LastAttended).Hours() / 24)
		}

		status, err := pc.ParticipantStatus(student.ID, pace)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		courseRuns, err := loadStudentCourseRuns(db, course.ID, student.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		testHistory, err := loadStudentTestHistory(db, course.ID, student.ID)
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
			Data: map[string]any{
				"Student":         student,
				"Pace":            pace,
				"CourseRunCount":  courseRunCount,
				"UnitsDone":       unitsDone,
				"TotalUnits":      len(units),
				"TestsPassed":     testsPassed,
				"TotalTests":      len(tests),
				"Failed":          stats.TotalFailures,
				"HasNextTest":     hasNextTest,
				"NextTest":        nextTestTitle,
				"OpenFailures":    openFailures,
				"HasAttended":     hasAttended,
				"DaysSinceLast":   daysSinceLast,
				"RegisteredAhead": stats.RegisteredAhead,
				"Status":          status,
				"CourseRuns":      courseRuns,
				"FinishedUnits":   finishedUnits,
				"InProgressUnits": inProgressUnits,
				"TestHistory":     testHistory,
			},
		})
	}
}

// CourseRunEnrollments shows a course run's roster with enroll/remove
// controls: the participants already enrolled in this run, and a select of
// the course's participants who are not.
func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if cu == nil && !user.IsStaff {
			http.Error(w, "forbidden", http.StatusForbidden)
			return
		}
		canManage := canManageEnrollments(user, cu)

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		type moveTargetRow struct {
			ID    int64
			Title string
		}
		type enrolledRow struct {
			EnrollmentID int64
			User         models.User
			MoveTargets  []moveTargetRow
		}
		rows, err := db.Query(`
			SELECT cre.id, u.id, u.username, u.email
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.course_run_id = ?
			ORDER BY u.username ASC`, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var enrolled []enrolledRow
		for rows.Next() {
			var e enrolledRow
			if err := rows.Scan(&e.EnrollmentID, &e.User.ID, &e.User.Username, &e.User.Email); err != nil {
				continue
			}
			enrolled = append(enrolled, e)
		}
		rows.Close()

		// For each enrolled participant, the runs of this course they are
		// not already in (never this run, never one they already hold) —
		// the "Move to another run" candidates (Requirement 4).
		for i := range enrolled {
			mtRows, err := db.Query(`
				SELECT id, title FROM course_runs
				WHERE course_id = ? AND id != ?
				  AND id NOT IN (SELECT course_run_id FROM course_run_enrollments WHERE user_id = ?)
				ORDER BY title ASC`, course.ID, runID, enrolled[i].User.ID)
			if err != nil {
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
			for mtRows.Next() {
				var mt moveTargetRow
				if err := mtRows.Scan(&mt.ID, &mt.Title); err != nil {
					continue
				}
				enrolled[i].MoveTargets = append(enrolled[i].MoveTargets, mt)
			}
			mtRows.Close()
		}

		type candidateRow struct {
			CourseUserID int64
			Username     string
			Email        string
		}
		candRows, err := db.Query(`
			SELECT cu.id, u.username, u.email
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.is_participant = 1
			  AND cu.user_id NOT IN (SELECT user_id FROM course_run_enrollments WHERE course_run_id = ?)
			ORDER BY u.username ASC`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var candidates []candidateRow
		for candRows.Next() {
			var c candidateRow
			if err := candRows.Scan(&c.CourseUserID, &c.Username, &c.Email); err != nil {
				continue
			}
			candidates = append(candidates, c)
		}
		candRows.Close()

		tmpl.Render(w, "courses/course_run_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":          *run,
				"Enrolled":     enrolled,
				"Candidates":   candidates,
				"CanManage":    canManage,
				"DeniedReason": deniedReasonIfAny(canManage),
			},
		})
	}
}

// deniedReasonIfAny returns the permission-denied message when canManage is
// false, and an empty string otherwise, so the enrollments page can tell a
// non-instructor why its controls are missing as soon as it opens.
func deniedReasonIfAny(canManage bool) string {
	if canManage {
		return ""
	}
	return permissionDeniedMessage
}

// CourseRunEnrollmentAdd enrolls a course participant, not already in this
// run, into it.
func CourseRunEnrollmentAdd(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)

		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}

		enrollmentsPath := "/courses/" + slug + "/instructor/courseruns/" + r.PathValue("id") + "/enrollments/"

		if !canManageEnrollments(user, cu) {
			SetFlash(w, FlashMessage{Type: "error", Message: permissionDeniedMessage})
			http.Redirect(w, r, enrollmentsPath, http.StatusFound)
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
			SELECT cu.user_id, u.username FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.id = ? AND cu.course_id = ? AND cu.is_participant = 1`,
			courseUserID, course.ID).Scan(&targetUserID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, enrollmentsPath, http.StatusFound)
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
			http.Redirect(w, r, enrollmentsPath, http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, run.Title)})
		http.Redirect(w, r, enrollmentsPath, http.StatusFound)
	}
}

// CourseRunEnrollmentRemove removes a participant from a run.
func CourseRunEnrollmentRemove(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		enrollmentID, _ := strconv.ParseInt(r.PathValue("enrollmentID"), 10, 64)

		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}

		enrollmentsPath := "/courses/" + slug + "/instructor/courseruns/" + r.PathValue("id") + "/enrollments/"

		if !canManageEnrollments(user, cu) {
			SetFlash(w, FlashMessage{Type: "error", Message: permissionDeniedMessage})
			http.Redirect(w, r, enrollmentsPath, http.StatusFound)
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
			WHERE cre.id = ? AND cre.course_run_id = ?`, enrollmentID, runID).Scan(&username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Enrollment not found."})
			http.Redirect(w, r, enrollmentsPath, http.StatusFound)
			return
		}

		db.Exec(`DELETE FROM course_run_enrollments WHERE id = ? AND course_run_id = ?`, enrollmentID, runID)

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, run.Title)})
		http.Redirect(w, r, enrollmentsPath, http.StatusFound)
	}
}

// CourseRunEnrollmentMove moves a participant from this run to another run
// of the same course, leaving every previously recorded test result intact
// (Requirement 3): it only changes which run the enrollment row points at,
// never touching test_registrations or test_results.
func CourseRunEnrollmentMove(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		enrollmentID, _ := strconv.ParseInt(r.PathValue("enrollmentID"), 10, 64)

		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}

		enrollmentsPath := "/courses/" + slug + "/instructor/courseruns/" + r.PathValue("id") + "/enrollments/"

		if !canManageEnrollments(user, cu) {
			SetFlash(w, FlashMessage{Type: "error", Message: permissionDeniedMessage})
			http.Redirect(w, r, enrollmentsPath, http.StatusFound)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		targetRunID, err := strconv.ParseInt(r.FormValue("target_run_id"), 10, 64)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Choose a run to move to."})
			http.Redirect(w, r, enrollmentsPath, http.StatusFound)
			return
		}

		var targetUserID int64
		var username string
		err = db.QueryRow(`
			SELECT u.id, u.username FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.id = ? AND cre.course_run_id = ?`, enrollmentID, runID).Scan(&targetUserID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Enrollment not found."})
			http.Redirect(w, r, enrollmentsPath, http.StatusFound)
			return
		}

		targetRun, err := loadCourseRun(db, targetRunID, course.ID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Target run not found."})
			http.Redirect(w, r, enrollmentsPath, http.StatusFound)
			return
		}

		var alreadyEnrolled int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			targetUserID, targetRunID).Scan(&alreadyEnrolled)
		if alreadyEnrolled > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant is already enrolled in that run."})
			http.Redirect(w, r, enrollmentsPath, http.StatusFound)
			return
		}

		_, err = db.Exec(`UPDATE course_run_enrollments SET course_run_id = ? WHERE id = ? AND course_run_id = ?`,
			targetRunID, enrollmentID, runID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not move participant."})
			http.Redirect(w, r, enrollmentsPath, http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s to %s.", username, targetRun.Title)})
		http.Redirect(w, r, enrollmentsPath, http.StatusFound)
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

		run, err := loadCourseRun(db, runID, course.ID)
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
				"Run":   *run,
				"Weeks": weeks,
			},
		})
	}
}

// CourseRunTestDates shows a run's own test-dates page: existing test
// dates (with links to record results / export registrations) and the
// test-date generation form.
func CourseRunTestDates(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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

// CourseRunTestDatesPost saves new test dates generated for the run.
func CourseRunTestDatesPost(db *sql.DB) http.HandlerFunc {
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

		testDatesPath := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/testdates/"

		firstDateStr := r.FormValue("first_date")
		firstTimeStr := r.FormValue("first_time")
		intervalWeeksStr := r.FormValue("interval")
		numberOfTestsStr := r.FormValue("number_of_tests")
		skipDatesStr := r.FormValue("skip_dates") // comma-separated dates
		removeExisting := r.FormValue("remove_existing") == "1"

		if firstDateStr == "" || firstTimeStr == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "First date and time are required."})
			http.Redirect(w, r, testDatesPath, http.StatusFound)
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
			http.Redirect(w, r, testDatesPath, http.StatusFound)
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
		http.Redirect(w, r, testDatesPath, http.StatusFound)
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
		cw.Write([]string{"Email", "First Name", "Last Name", "Test", "Test #", "Registered At", "Attended", "Score %", "Passed", "Notes"})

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

		courseTests, err := loadCourseTests(db, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		participants, err := loadParticipantOptions(db, course.ID)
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
				"Tests":         courseTests,
				"Participants":  participants,
			},
		})
	}
}

// loadCourseTests loads all tests of a course, ordered by running number.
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

// participantOption is an option in the Add-participant select: a course
// participant identified by username (Requirement: participants are always
// identified by username, not name, on this page).
type participantOption struct {
	UserID   int64
	Username string
}

// loadParticipantOptions returns the course's participants for the
// Add-participant select, ordered by username.
func loadParticipantOptions(db *sql.DB, courseID int64) ([]participantOption, error) {
	rows, err := db.Query(`
		SELECT u.id, u.username FROM course_users cu
		JOIN users u ON u.id = cu.user_id
		WHERE cu.course_id = ? AND cu.is_participant = 1
		ORDER BY u.username ASC`, courseID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var options []participantOption
	for rows.Next() {
		var o participantOption
		if err := rows.Scan(&o.UserID, &o.Username); err != nil {
			return nil, err
		}
		options = append(options, o)
	}
	return options, rows.Err()
}

// nextNotYetPassedTest returns a participant's next not-yet-passed test in a
// course: the lowest-numbered test for which the participant has no recorded
// passing result (attended and graded as passed). Returns nil if every test
// has a passing result.
func nextNotYetPassedTest(db *sql.DB, courseID, userID int64) (*models.Test, error) {
	var t models.Test
	err := db.QueryRow(`
		SELECT t.id, t.course_id, t.running_number, t.title, t.description, t.after_unit_id
		FROM tests t
		WHERE t.course_id = ?
		  AND NOT EXISTS (
		      SELECT 1 FROM test_registrations tr
		      JOIN test_results res ON res.test_registration_id = tr.id
		      WHERE tr.user_id = ? AND tr.test_id = t.id
		        AND res.attended = 1 AND res.passed = 1
		  )
		ORDER BY t.running_number ASC
		LIMIT 1`, courseID, userID).Scan(
		&t.ID, &t.CourseID, &t.RunningNumber, &t.Title, &t.Description, &t.AfterUnitID)
	if err == sql.ErrNoRows {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &t, nil
}

// resolveTargetTest resolves the test a walk-in registration or a
// registration's test change should use: the explicitly chosen test if
// testIDStr names one, otherwise the participant's next not-yet-passed test
// (Requirement 4). Returns a user-facing error message if no test could be
// resolved.
func resolveTargetTest(db *sql.DB, courseID, userID int64, testIDStr string) (*models.Test, string) {
	testIDStr = trimSpace(testIDStr)
	if testIDStr != "" {
		testID, err := strconv.ParseInt(testIDStr, 10, 64)
		if err != nil {
			return nil, "Choose a valid test."
		}
		var t models.Test
		err = db.QueryRow(`
			SELECT id, course_id, running_number, title, description, after_unit_id
			FROM tests WHERE id = ? AND course_id = ?`, testID, courseID).
			Scan(&t.ID, &t.CourseID, &t.RunningNumber, &t.Title, &t.Description, &t.AfterUnitID)
		if err != nil {
			return nil, "Test not found."
		}
		return &t, ""
	}

	t, err := nextNotYetPassedTest(db, courseID, userID)
	if err != nil {
		return nil, "Could not determine the participant's next test."
	}
	if t == nil {
		return nil, "This participant has passed every test — choose a test."
	}
	return t, ""
}

// loadTestDateForCourse loads a test date and confirms it belongs to course.
func loadTestDateForCourse(db *sql.DB, testDateID, courseID int64) (*models.TestDate, error) {
	var td models.TestDate
	var runCourseID int64
	err := db.QueryRow(`
		SELECT td.id, td.course_run_id, td.scheduled_at, td.registration_deadline, cr.course_id
		FROM test_dates td JOIN course_runs cr ON cr.id = td.course_run_id
		WHERE td.id = ?`, testDateID).Scan(&td.ID, &td.CourseRunID, &td.ScheduledAt, &td.RegistrationDeadline, &runCourseID)
	if err != nil {
		return nil, err
	}
	if runCourseID != courseID {
		return nil, sql.ErrNoRows
	}
	return &td, nil
}

// AddWalkinRegistration registers a course participant, not already
// registered for the chosen test on this date, for that test on this test
// date. It never creates a score or pass/fail — the new registration starts
// ungraded (Requirements 1, 2, 6, 9).
func AddWalkinRegistration(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		testDateIDStr := r.PathValue("id")
		testDateID, _ := strconv.ParseInt(testDateIDStr, 10, 64)
		resultsPath := "/courses/" + slug + "/instructor/test-dates/" + testDateIDStr + "/results/"

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if _, err := loadTestDateForCourse(db, testDateID, course.ID); err != nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		userID, err := strconv.ParseInt(r.FormValue("user_id"), 10, 64)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Choose a participant."})
			http.Redirect(w, r, resultsPath, http.StatusFound)
			return
		}

		var username string
		err = db.QueryRow(`
			SELECT u.username FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.user_id = ? AND cu.course_id = ? AND cu.is_participant = 1`,
			userID, course.ID).Scan(&username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, resultsPath, http.StatusFound)
			return
		}

		test, errMsg := resolveTargetTest(db, course.ID, userID, r.FormValue("test_id"))
		if errMsg != "" {
			SetFlash(w, FlashMessage{Type: "error", Message: errMsg})
			http.Redirect(w, r, resultsPath, http.StatusFound)
			return
		}

		var dup int
		db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE user_id = ? AND test_id = ? AND test_date_id = ?`,
			userID, test.ID, testDateID).Scan(&dup)
		if dup > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf(
				"%s is already registered for %s on this date.", username, test.Title)})
			http.Redirect(w, r, resultsPath, http.StatusFound)
			return
		}

		if _, err := db.Exec(`INSERT INTO test_registrations (user_id, test_id, test_date_id) VALUES (?, ?, ?)`,
			userID, test.ID, testDateID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not register participant."})
			http.Redirect(w, r, resultsPath, http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf(
			"Registered %s for %s.", username, test.Title)})
		http.Redirect(w, r, resultsPath, http.StatusFound)
	}
}

// ChangeRegistrationTest re-points an existing registration to a different
// test on the same test date, leaving any recorded score, pass/fail,
// attendance and note on it untouched (Requirements 3, 6, 9).
func ChangeRegistrationTest(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		testDateIDStr := r.PathValue("id")
		testDateID, _ := strconv.ParseInt(testDateIDStr, 10, 64)
		regID, _ := strconv.ParseInt(r.PathValue("regID"), 10, 64)
		resultsPath := "/courses/" + slug + "/instructor/test-dates/" + testDateIDStr + "/results/"

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if _, err := loadTestDateForCourse(db, testDateID, course.ID); err != nil {
			http.NotFound(w, r)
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
			WHERE tr.id = ? AND tr.test_date_id = ?`, regID, testDateID).Scan(&userID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Registration not found."})
			http.Redirect(w, r, resultsPath, http.StatusFound)
			return
		}

		test, errMsg := resolveTargetTest(db, course.ID, userID, r.FormValue("test_id"))
		if errMsg != "" {
			SetFlash(w, FlashMessage{Type: "error", Message: errMsg})
			http.Redirect(w, r, resultsPath, http.StatusFound)
			return
		}

		var dup int
		db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE user_id = ? AND test_id = ? AND test_date_id = ? AND id != ?`,
			userID, test.ID, testDateID, regID).Scan(&dup)
		if dup > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf(
				"%s is already registered for %s on this date.", username, test.Title)})
			http.Redirect(w, r, resultsPath, http.StatusFound)
			return
		}

		if _, err := db.Exec(`UPDATE test_registrations SET test_id = ? WHERE id = ? AND test_date_id = ?`,
			test.ID, regID, testDateID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not change the registration's test."})
			http.Redirect(w, r, resultsPath, http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf(
			"Moved %s's registration to %s.", username, test.Title)})
		http.Redirect(w, r, resultsPath, http.StatusFound)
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

		var rejected []string
		for _, regID := range regIDs {
			key := strconv.FormatInt(regID, 10)
			attended := r.FormValue("attended_"+key) == "1"
			scoreStr := trimSpace(r.FormValue("score_" + key))
			passedStr := r.FormValue("passed_" + key)
			notes := r.FormValue("notes_" + key)

			var score *float64
			scoreValid := true
			if scoreStr != "" {
				s, err := strconv.ParseFloat(scoreStr, 64)
				if err != nil || s < 0 || s > 100 {
					scoreValid = false
					rejected = append(rejected, key)
				} else {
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

			if scoreValid {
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
			} else {
				// Score is out of range: leave the previously stored score
				// untouched, but still record the other fields.
				_, err = db.Exec(`
					INSERT INTO test_results (test_registration_id, attended, passed, notes, recorded_by_id)
					VALUES (?, ?, ?, ?, ?)
					ON CONFLICT(test_registration_id) DO UPDATE SET
						attended = excluded.attended,
						passed = excluded.passed,
						notes = excluded.notes,
						recorded_at = CURRENT_TIMESTAMP,
						recorded_by_id = excluded.recorded_by_id`,
					regID, boolToInt(attended), passed, notes, user.ID)
			}
			if err != nil {
				// Log but continue
				_ = err
			}
		}

		if len(rejected) > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf(
				"Score must be a number between 0 and 100. Rejected for registration(s): %s. Other changes were saved.",
				strings.Join(rejected, ", "))})
		} else {
			SetFlash(w, FlashMessage{Type: "success", Message: "Results saved."})
		}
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
