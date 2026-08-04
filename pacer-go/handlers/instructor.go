package handlers

import (
	"database/sql"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"math"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"

	"pacer/models"
	"pacer/services"
)

// requireInstructor checks that the current user is an instructor for the course,
// or a staff user (who acts across every course). Returns course and courseUser
// or writes error and returns nil, nil.
func requireInstructor(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil
	}
	if (cu == nil || !cu.IsInstructor) && !user.IsStaff {
		http.Error(w, "forbidden", http.StatusForbidden)
		return nil, nil
	}
	return course, cu
}

// manageMessage is the standard refusal shown to participants who may view a
// run's enrollment surface but may not change enrollments or create/edit runs.
const manageMessage = "Only instructors can change enrollments."

// canManageEnrollments reports whether the user may create/edit course runs and
// change enrollments: any instructor of the course, or a staff user.
func canManageEnrollments(user *models.User, cu *models.CourseUser) bool {
	if user == nil {
		return false
	}
	if user.IsStaff {
		return true
	}
	return cu != nil && cu.IsInstructor
}

// loadCourseForRunView loads a course by slug together with the current user's
// course-user row and whether they may manage runs. A missing course writes 404.
// Unlike requireInstructor it never rejects the viewer: pages that use it are
// viewable by anyone who reaches them, with the mutating controls gated on the
// returned canManage flag.
func loadCourseForRunView(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser, bool) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil, false
	}
	return course, cu, canManageEnrollments(user, cu)
}

// requireEnrollmentManager checks that the current user may create/edit course
// runs and change enrollments (an instructor of the course or a staff user). On
// success it returns the course and the user's course-user row. On refusal it
// flashes the standard message and redirects to redirectURL.
func requireEnrollmentManager(w http.ResponseWriter, r *http.Request, db *sql.DB, slug, redirectURL string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil
	}
	if !canManageEnrollments(user, cu) {
		SetFlash(w, FlashMessage{Type: "error", Message: manageMessage})
		http.Redirect(w, r, redirectURL, http.StatusFound)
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

			// Compute RAG status
			status, _ := pc.ParticipantStatus(p.User.ID, p.Pace)
			p.Status = status

			// Count failed tests (attended and graded as failing only)
			failed, _ := pc.CountFailedTests(p.User.ID, p.Pace)
			p.Failed = failed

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

// ManageCourseRuns shows the course runs list with identity attributes.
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
		scopeFilter := r.URL.Query().Get("scope")
		if scopeFilter == "" {
			scopeFilter = "all"
		}

		rows, err := db.Query(`
			SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date, cr.weeks, cr.excluded_weeks,
			       cr.test_date_count, cr.enrollment_open, cr.semester, cr.study_program, cr.course_level,
			       cr.instructor_id, cr.status, u.username
			FROM course_runs cr
			LEFT JOIN users u ON u.id = cr.instructor_id
			WHERE cr.course_id = ?
			  AND (? = 'all' OR cr.status = ?)
			  AND (? = 'all' OR cr.instructor_id = ?)
			ORDER BY cr.semester DESC, cr.study_program ASC, cr.course_level ASC`,
			course.ID, statusFilter, statusFilter, scopeFilter, user.ID)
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
			var instructorID sql.NullInt64
			var instructorName sql.NullString
			if err := rows.Scan(
				&item.Run.ID, &item.Run.CourseID, &item.Run.Title, &item.Run.StartDate, &item.Run.EndDate,
				&item.Run.Weeks, &excludedJSON, &item.Run.TestDateCount, &item.Run.EnrollmentOpen,
				&item.Run.Semester, &item.Run.StudyProgram, &item.Run.CourseLevel,
				&instructorID, &item.Run.Status, &instructorName,
			); err != nil {
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
			json.Unmarshal([]byte(excludedJSON), &item.Run.ExcludedWeeks)
			if instructorID.Valid {
				id := instructorID.Int64
				item.Run.InstructorID = &id
			}
			if instructorName.Valid {
				item.Run.InstructorName = instructorName.String
			}
			db.QueryRow(`SELECT COUNT(*) FROM test_dates WHERE course_run_id = ?`, item.Run.ID).Scan(&item.TestDateCount)
			// The Enrolled count excludes staff-role users and any enrollment in
			// a Demo run, so neither contributes to the course-run list's total.
			db.QueryRow(`
				SELECT COUNT(*) FROM course_run_enrollments cre
				JOIN users u ON u.id = cre.user_id
				JOIN course_runs cr ON cr.id = cre.course_run_id
				WHERE cre.course_run_id = ? AND u.is_staff = 0 AND cr.status != 'demo'`,
				item.Run.ID).Scan(&item.EnrollmentCount)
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
				"ScopeFilter":  scopeFilter,
			},
		})
	}
}

// semesterRe matches the semester format YYYY-(SS|WS).
var semesterRe = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

// loadCourseRun loads a single course run that belongs to the given course,
// joining the assigned instructor's username.
func loadCourseRun(db *sql.DB, runID, courseID int64) (*models.CourseRun, error) {
	var run models.CourseRun
	var excludedJSON string
	var instructorID sql.NullInt64
	var instructorName sql.NullString
	err := db.QueryRow(`
		SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date, cr.weeks, cr.excluded_weeks,
		       cr.test_date_count, cr.enrollment_open, cr.semester, cr.study_program, cr.course_level,
		       cr.instructor_id, cr.status, u.username
		FROM course_runs cr
		LEFT JOIN users u ON u.id = cr.instructor_id
		WHERE cr.id = ? AND cr.course_id = ?`, runID, courseID).Scan(
		&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.EndDate,
		&run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
		&run.Semester, &run.StudyProgram, &run.CourseLevel,
		&instructorID, &run.Status, &instructorName,
	)
	if err != nil {
		return nil, err
	}
	json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
	if instructorID.Valid {
		id := instructorID.Int64
		run.InstructorID = &id
	}
	if instructorName.Valid {
		run.InstructorName = instructorName.String
	}
	return &run, nil
}

// LoadInstructorRuns returns the Active course runs for which the given user is
// the assigned instructor, ordered by id for a stable menu listing.
func LoadInstructorRuns(db *sql.DB, courseID, userID int64) ([]models.CourseRun, error) {
	rows, err := db.Query(`
		SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date,
		       cr.weeks, cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
		       cr.semester, cr.study_program, cr.course_level, cr.instructor_id, cr.status
		FROM course_runs cr
		WHERE cr.course_id = ? AND cr.instructor_id = ? AND cr.status = 'active'
		ORDER BY cr.id ASC`, courseID, userID)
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
			return nil, err
		}
		json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
		if instructorID.Valid {
			id := instructorID.Int64
			run.InstructorID = &id
		}
		runs = append(runs, run)
	}
	return runs, rows.Err()
}

// instructorCandidates returns every staff user together with every instructor
// of the course — the candidate pool for a run's assigned instructor. The run's
// currently assigned instructor, if any, is always included.
func instructorCandidates(db *sql.DB, courseID int64, currentID *int64) ([]models.User, error) {
	rows, err := db.Query(`
		SELECT DISTINCT u.id, u.email, u.username, u.first_name, u.last_name
		FROM users u
		WHERE u.is_staff = 1
		   OR u.id IN (SELECT user_id FROM course_users WHERE course_id = ? AND is_instructor = 1)
		ORDER BY u.username ASC`, courseID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var candidates []models.User
	for rows.Next() {
		var u models.User
		if err := rows.Scan(&u.ID, &u.Email, &u.Username, &u.FirstName, &u.LastName); err != nil {
			return nil, err
		}
		candidates = append(candidates, u)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}

	if currentID != nil {
		found := false
		for _, u := range candidates {
			if u.ID == *currentID {
				found = true
				break
			}
		}
		if !found {
			var u models.User
			err := db.QueryRow(`SELECT id, email, username, first_name, last_name FROM users WHERE id = ?`, *currentID).
				Scan(&u.ID, &u.Email, &u.Username, &u.FirstName, &u.LastName)
			if err == nil {
				candidates = append(candidates, u)
			}
		}
	}
	return candidates, nil
}

// parseExcludedWeeks parses a comma-separated list of week numbers.
func parseExcludedWeeks(s string) ([]int, error) {
	var weeks []int
	for _, part := range splitComma(s) {
		n, err := strconv.Atoi(part)
		if err != nil {
			return nil, err
		}
		weeks = append(weeks, n)
	}
	return weeks, nil
}

// formRunValues reads the shared create/edit form fields into a struct.
type formRunValues struct {
	Title          string
	Semester       string
	StudyProgram   string
	CourseLevel    string
	Status         string
	StartDate      string
	EndDate        string
	Weeks          int
	TestDateCount  int
	InstructorID   *int64
	ExcludedWeeks  []int
	excludedJSON   string
}

// parseRunForm extracts and lightly validates the create/edit form fields.
// It returns an error message suitable for a flash when a field is unusable.
func parseRunForm(r *http.Request) (formRunValues, string) {
	var v formRunValues
	v.Title = strings.TrimSpace(r.FormValue("title"))
	v.Semester = strings.TrimSpace(r.FormValue("semester"))
	v.StudyProgram = r.FormValue("study_program")
	v.CourseLevel = r.FormValue("course_level")
	v.Status = strings.ToLower(r.FormValue("status"))
	if v.Status != "completed" && v.Status != "demo" {
		v.Status = "active"
	}
	v.StartDate = r.FormValue("start_date")
	v.EndDate = r.FormValue("end_date")

	v.Weeks, _ = strconv.Atoi(r.FormValue("weeks"))
	if v.Weeks <= 0 {
		v.Weeks = 12
	}
	v.TestDateCount, _ = strconv.Atoi(r.FormValue("test_date_count"))
	if v.TestDateCount <= 0 {
		v.TestDateCount = 6
	}
	if inst := r.FormValue("instructor"); inst != "" {
		if id, err := strconv.ParseInt(inst, 10, 64); err == nil {
			v.InstructorID = &id
		}
	}

	weeks, err := parseExcludedWeeks(r.FormValue("excluded_weeks"))
	if err != nil {
		return v, "Excluded weeks must be comma-separated numbers."
	}
	v.ExcludedWeeks = weeks
	excludedJSON, _ := json.Marshal(weeks)
	v.excludedJSON = string(excludedJSON)

	if v.Title == "" || v.StartDate == "" || v.EndDate == "" {
		return v, "Title, start date and end date are required."
	}
	return v, ""
}

// CourseRunCreateDispatch routes the create-form path (courseruns/new/) which is
// registered through the {id} wildcard because Go's ServeMux rejects a literal
// "new" segment alongside a {id} wildcard under the same prefix.
func CourseRunCreateDispatch(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if r.PathValue("id") != "new" {
			http.NotFound(w, r)
			return
		}
		if r.Method == http.MethodPost {
			CourseRunCreatePost(db)(w, r)
			return
		}
		CourseRunCreateForm(db, tmpl)(w, r)
	}
}

// CourseRunCreateForm shows the create course run form. Non-managers see the
// page without the form and are told why.
func CourseRunCreateForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu, canManage := loadCourseForRunView(w, r, db, slug)
		if course == nil {
			return
		}

		var instructors []models.User
		if canManage {
			var err error
			instructors, err = instructorCandidates(db, course.ID, nil)
			if err != nil {
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
		}

		tmpl.Render(w, "courses/course_run_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"IsEdit":             false,
				"Run":                nil,
				"Instructors":        instructors,
				"SelectedInstructor": "",
				"ExcludedWeeks":      "",
				"CanManage":          canManage,
				"ManageMessage":      manageMessage,
			},
		})
	}
}

// CourseRunCreatePost creates a new course run.
func CourseRunCreatePost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")

		course, _ := requireEnrollmentManager(w, r, db, slug, "/courses/"+slug+"/instructor/courseruns/new/")
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		v, msg := parseRunForm(r)
		if msg != "" {
			SetFlash(w, FlashMessage{Type: "error", Message: msg})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new/", http.StatusFound)
			return
		}

		// The semester format rule applies to every status except Demo.
		if v.Status != "demo" && v.Semester != "" && !semesterRe.MatchString(v.Semester) {
			SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new/", http.StatusFound)
			return
		}

		_, err := db.Exec(`
			INSERT INTO course_runs (course_id, title, start_date, end_date, weeks, excluded_weeks, test_date_count,
			                         semester, study_program, course_level, instructor_id, status)
			VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
			course.ID, v.Title, v.StartDate, v.EndDate, v.Weeks, v.excludedJSON, v.TestDateCount,
			v.Semester, v.StudyProgram, v.CourseLevel, v.InstructorID, v.Status)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not create course run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new/", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
	}
}

// CourseRunEditForm shows the edit course run form. Non-managers see the page
// without the form and are told why.
func CourseRunEditForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu, canManage := loadCourseForRunView(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		var instructors []models.User
		if canManage {
			instructors, err = instructorCandidates(db, course.ID, run.InstructorID)
			if err != nil {
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
		}

		excludedStrs := make([]string, len(run.ExcludedWeeks))
		for i, w := range run.ExcludedWeeks {
			excludedStrs[i] = strconv.Itoa(w)
		}
		selectedInstructor := ""
		if run.InstructorID != nil {
			selectedInstructor = strconv.FormatInt(*run.InstructorID, 10)
		}

		tmpl.Render(w, "courses/course_run_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"IsEdit":             true,
				"Run":                run,
				"Instructors":        instructors,
				"SelectedInstructor": selectedInstructor,
				"ExcludedWeeks":      strings.Join(excludedStrs, ", "),
				"CanManage":          canManage,
				"ManageMessage":      manageMessage,
			},
		})
	}
}

// CourseRunEditPost updates an existing course run.
func CourseRunEditPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, _ := requireEnrollmentManager(w, r, db, slug, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit/")
		if course == nil {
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

		v, msg := parseRunForm(r)
		if msg != "" {
			SetFlash(w, FlashMessage{Type: "error", Message: msg})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit/", http.StatusFound)
			return
		}

		if v.Status != "demo" && v.Semester != "" && !semesterRe.MatchString(v.Semester) {
			SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit/", http.StatusFound)
			return
		}

		_, err := db.Exec(`
			UPDATE course_runs SET title = ?, start_date = ?, end_date = ?, weeks = ?, excluded_weeks = ?,
			       test_date_count = ?, semester = ?, study_program = ?, course_level = ?, instructor_id = ?, status = ?
			WHERE id = ?`,
			v.Title, v.StartDate, v.EndDate, v.Weeks, v.excludedJSON, v.TestDateCount,
			v.Semester, v.StudyProgram, v.CourseLevel, v.InstructorID, v.Status, runID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not update course run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit/", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
	}
}

// CourseRunTestDates shows a run's test dates with actions and a generation form.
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

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		type TestDateItem struct {
			TestDate          models.TestDate
			RegistrationCount int
		}
		tdRows, err := db.Query(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer tdRows.Close()
		var testDates []TestDateItem
		for tdRows.Next() {
			var td TestDateItem
			if err := tdRows.Scan(&td.TestDate.ID, &td.TestDate.CourseRunID, &td.TestDate.ScheduledAt, &td.TestDate.RegistrationDeadline); err != nil {
				continue
			}
			db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ?`, td.TestDate.ID).Scan(&td.RegistrationCount)
			testDates = append(testDates, td)
		}

		tmpl.Render(w, "courses/course_run_test_dates.html", PageData{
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

// generateTestDates inserts new test dates for a run from the generation form
// values and returns how many were created. Dates whose YYYY-MM-DD key is in
// skipSet are not generated.
func generateTestDates(db *sql.DB, run *models.CourseRun, firstDateStr, firstTimeStr, intervalStr, countStr string, skipSet map[string]bool) (int, error) {
	if firstDateStr == "" || firstTimeStr == "" {
		return 0, fmt.Errorf("first date and time are required")
	}
	intervalWeeks, _ := strconv.Atoi(intervalStr)
	if intervalWeeks < 1 {
		intervalWeeks = 1
	}
	count := run.TestDateCount
	if n, err := strconv.Atoi(countStr); err == nil && n > 0 {
		count = n
	}

	berlin, _ := time.LoadLocation("Europe/Berlin")
	firstDateTime, err := time.ParseInLocation("2006-01-02 15:04", firstDateStr+" "+firstTimeStr, berlin)
	if err != nil {
		return 0, fmt.Errorf("invalid date/time format")
	}

	generated := 0
	current := firstDateTime
	for generated < count {
		dateKey := current.Format("2006-01-02")
		if !skipSet[dateKey] {
			// registration_deadline = midnight (00:00) the day before in Berlin
			deadline := time.Date(current.Year(), current.Month(), current.Day(), 0, 0, 0, 0, berlin)
			deadline = deadline.AddDate(0, 0, -1)

			if _, err := db.Exec(`INSERT INTO test_dates (course_run_id, scheduled_at, registration_deadline) VALUES (?, ?, ?)`,
				run.ID, current, deadline); err != nil {
				return generated, err
			}
			generated++
		}
		current = current.AddDate(0, 0, intervalWeeks*7)
	}
	return generated, nil
}

// CourseRunTestDatesPost creates test dates from the generation form on the
// run's test-dates page.
func CourseRunTestDatesPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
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

		generated, err := generateTestDates(db, run,
			r.FormValue("first_date"), r.FormValue("first_time"),
			r.FormValue("interval"), r.FormValue("number_of_tests"), nil)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: err.Error()})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/testdates/", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Created %d test dates.", generated)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/testdates/", http.StatusFound)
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
				"Run":   run,
				"Weeks": weeks,
			},
		})
	}
}

// RunParticipantRow is one row of a course-run overview: a participant enrolled
// in the run, with their progress figures derived from the same
// ProgressCalculator the course-wide overview used, and the whole-history
// metrics shown in the new columns.
type RunParticipantRow struct {
	User        models.User
	Pace        string
	UnitsDone   int
	TotalUnits  int
	TestsPassed int
	TotalTests  int
	// Failed is the participant's total number of failed sittings across their
	// entire history in the course (attended and graded as failing), replacing
	// the previous count of distinct tests whose latest attempt is a fail.
	Failed int
	// OpenFailures is how many failed sittings they have of their next test;
	// nil when they have passed every test and have no next test.
	OpenFailures *int
	// DaysSinceAttended is the number of whole days since their most recent
	// attended test, or nil when they have never attended one.
	DaysSinceAttended *int
	// RegisteredAhead reports whether the participant has any test registered
	// for a date still in the future.
	RegisteredAhead bool
	// NextTestID is the participant's next not-yet-passed test, 0 when they have
	// passed every test. It is not shown as its own column; the open-failures
	// figure and the next-test summary both depend on it.
	NextTestID int64
	Status     string
	// CourseRuns is the number of non-Demo runs the participant is enrolled in,
	// read the same regardless of which run's overview is open.
	CourseRuns int
}

// RunOverviewTestSummary is one row of the next-test summary below a course-run
// overview's participant table: for a test of the course, how many of this run's
// participants have that test up next, and how many of those are on a
// second-or-later try.
type RunOverviewTestSummary struct {
	Test             models.Test
	UpNext           int
	SecondOrLaterTry int
}

// CourseRunOverview shows one run's overview: its identity header, the progress
// table of exactly the participants enrolled in that run, and the next-test
// summary of how those participants are distributed across the course's tests.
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

		pc := services.NewProgressCalculator(db, *course)
		var participants []RunParticipantRow
		for rows.Next() {
			var p RunParticipantRow
			if err := rows.Scan(&p.User.ID, &p.User.Email, &p.User.Username, &p.User.FirstName, &p.User.LastName, &p.Pace); err != nil {
				continue
			}

			// Course runs count: the number of non-Demo runs this participant is
			// enrolled in, so a Demo-run enrollment never inflates the figure.
			db.QueryRow(`
				SELECT COUNT(*) FROM course_run_enrollments cre
				JOIN course_runs cr ON cr.id = cre.course_run_id
				WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'demo'`,
				p.User.ID, course.ID).Scan(&p.CourseRuns)

			units, _ := pc.ComputeUnitsWithStatus(p.User.ID, p.Pace)
			tests, _ := pc.ComputeTestsWithStatus(p.User.ID, p.Pace)
			status, _ := pc.ParticipantStatus(p.User.ID, p.Pace)

			p.TotalUnits = len(units)
			p.TotalTests = len(tests)
			for _, u := range units {
				if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
					p.UnitsDone++
				}
			}
			for _, t := range tests {
				switch t.Status {
				case services.StatusPassedOnTime, services.StatusPassedLate:
					p.TestsPassed++
				}
			}
			p.Status = status

			// Whole-history metrics: total failed sittings, days since the most
			// recent attended test, and whether any registration is ahead.
			var failedSittings map[int64]int
			metrics, _ := pc.RunOverviewMetrics(p.User.ID)
			if metrics != nil {
				failedSittings = metrics.FailedSittings
				for _, n := range failedSittings {
					p.Failed += n
				}
				if metrics.LastAttended != nil {
					days := int(time.Since(*metrics.LastAttended).Hours() / 24)
					p.DaysSinceAttended = &days
				}
				p.RegisteredAhead = metrics.RegisteredAhead
			}

			// The next not-yet-passed test feeds the open-failures figure and the
			// next-test summary below.
			if next, err := pc.NextNotPassedTest(p.User.ID); err == nil && next != nil {
				p.NextTestID = next.ID
				open := failedSittings[next.ID]
				p.OpenFailures = &open
			}

			participants = append(participants, p)
		}
		if err := rows.Err(); err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		// CSV export
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="course_run_%d_participants.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Email", "First Name", "Last Name", "Pace", "Units Done", "Total Units", "Tests Passed", "Total Tests", "Test Failures", "Open Failures", "Days Since Last Attended", "Registered Ahead", "Status"})
			for _, p := range participants {
				openFailures := ""
				if p.OpenFailures != nil {
					openFailures = strconv.Itoa(*p.OpenFailures)
				}
				daysSince := ""
				if p.DaysSinceAttended != nil {
					daysSince = strconv.Itoa(*p.DaysSinceAttended)
				}
				registeredAhead := ""
				if p.RegisteredAhead {
					registeredAhead = "Yes"
				}
				cw.Write([]string{
					p.User.Email, p.User.FirstName, p.User.LastName,
					p.Pace,
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.TestsPassed), strconv.Itoa(p.TotalTests),
					strconv.Itoa(p.Failed),
					openFailures, daysSince, registeredAhead,
					p.Status,
				})
			}
			cw.Flush()
			return
		}

		// Next-test summary: one row per course test in order, counting this
		// run's participants whose next not-yet-passed test it is and, of those,
		// how many have failed it at least once before.
		courseTests, err := loadCourseTests(db, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		summary := make([]RunOverviewTestSummary, len(courseTests))
		summaryByTest := make(map[int64]*RunOverviewTestSummary, len(courseTests))
		for i, t := range courseTests {
			summary[i] = RunOverviewTestSummary{Test: t}
			summaryByTest[t.ID] = &summary[i]
		}
		for _, p := range participants {
			if p.NextTestID == 0 {
				continue
			}
			if s := summaryByTest[p.NextTestID]; s != nil {
				s.UpNext++
				if p.OpenFailures != nil && *p.OpenFailures > 0 {
					s.SecondOrLaterTry++
				}
			}
		}

		tmpl.Render(w, "courses/course_run_overview.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":          run,
				"Participants": participants,
				"Summary":      summary,
			},
		})
	}
}

// StudentDetailData carries everything the student detail page renders: the
// same whole-history headline figures the course-run overview shows, the runs
// the student is enrolled in, their unit progress and their complete test
// history.
type StudentDetailData struct {
	Student           models.User
	Pace              string
	CourseRuns        int
	UnitsDone         int
	TotalUnits        int
	TestsPassed       int
	TotalTests        int
	TestFailures      int
	OpenFailures      *int
	DaysSinceAttended *int
	RegisteredAhead   bool
	NextTest          *models.Test
	Status            string
	Runs              []StudentRunRow
	FinishedUnits     []StudentUnitRow
	InProgressUnits   []StudentUnitRow
	TestSittings      []TestSittingRow
}

// StudentRunRow is one course run the student is or was enrolled in.
type StudentRunRow struct {
	Run      models.CourseRun
	Sequence int
}

// StudentUnitRow is one unit the student has started or finished.
type StudentUnitRow struct {
	Unit       models.Unit
	StartedAt  *time.Time
	FinishedAt *time.Time
}

// TestSittingRow is one test registration together with its recorded result,
// if any. A nil Result means the sitting is still awaiting a result.
type TestSittingRow struct {
	Test         models.Test
	TestDate     models.TestDate
	Registration models.TestRegistration
	Result       *models.TestResult
}

// StudentDetail shows one participant's whole-history detail page. It is a
// read-only page for instructors: it gathers the headline statistics, the runs
// the student is enrolled in, their unit progress and their complete test
// history, all derived at display time from data that already exists.
func StudentDetail(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		userIDStr := r.PathValue("userID")
		userID, _ := strconv.ParseInt(userIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// The student must be a participant of the course.
		var student models.User
		var pace string
		err := db.QueryRow(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name,
			       COALESCE(cu2.pace, 'normal')
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.course_id = ? AND cu2.is_participant = 1 AND u.id = ?`,
			course.ID, userID).Scan(
			&student.ID, &student.Email, &student.Username, &student.FirstName,
			&student.LastName, &pace)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		d := StudentDetailData{Student: student, Pace: pace}

		pc := services.NewProgressCalculator(db, *course)

		// Course runs count: the non-Demo runs this participant is enrolled in,
		// read exactly as the course-run overview counts it.
		db.QueryRow(`
			SELECT COUNT(*) FROM course_run_enrollments cre
			JOIN course_runs cr ON cr.id = cre.course_run_id
			WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'demo'`,
			userID, course.ID).Scan(&d.CourseRuns)

		// Units and tests progress, plus the overall status, from the same
		// calculator the course-run overview uses.
		units, _ := pc.ComputeUnitsWithStatus(userID, pace)
		tests, _ := pc.ComputeTestsWithStatus(userID, pace)
		status, _ := pc.ParticipantStatus(userID, pace)
		d.TotalUnits = len(units)
		d.TotalTests = len(tests)
		for _, u := range units {
			if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
				d.UnitsDone++
			}
		}
		for _, t := range tests {
			switch t.Status {
			case services.StatusPassedOnTime, services.StatusPassedLate:
				d.TestsPassed++
			}
		}
		d.Status = status

		// Whole-history metrics: total failed sittings, days since the most
		// recent attended test, and whether any registration is still ahead.
		var failedSittings map[int64]int
		if metrics, err := pc.RunOverviewMetrics(userID); err == nil && metrics != nil {
			failedSittings = metrics.FailedSittings
			for _, n := range failedSittings {
				d.TestFailures += n
			}
			if metrics.LastAttended != nil {
				days := int(time.Since(*metrics.LastAttended).Hours() / 24)
				d.DaysSinceAttended = &days
			}
			d.RegisteredAhead = metrics.RegisteredAhead
		}

		// The next not-yet-passed test, and the open-failures figure for it.
		if next, err := pc.NextNotPassedTest(userID); err == nil && next != nil {
			d.NextTest = next
			open := failedSittings[next.ID]
			d.OpenFailures = &open
		}

		// The runs the student is enrolled in, their unit progress and their
		// complete test history.
		d.Runs = loadStudentRuns(db, course.ID, userID)
		d.FinishedUnits, d.InProgressUnits = loadStudentUnitProgress(db, course.ID, userID)
		d.TestSittings = loadStudentTestHistory(db, course.ID, userID)

		tmpl.Render(w, "courses/student_detail.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"StudentDetail": d,
			},
		})
	}
}

// loadStudentRuns returns the non-Demo course runs a student is enrolled in,
// ordered by their sequence within the course.
func loadStudentRuns(db *sql.DB, courseID, userID int64) []StudentRunRow {
	rows, err := db.Query(`
		SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date, cr.weeks,
		       cr.excluded_weeks, cr.test_date_count, cr.enrollment_open, cr.semester,
		       cr.study_program, cr.course_level, cr.instructor_id, cr.status, cre.sequence
		FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'demo'
		ORDER BY cre.sequence ASC`, userID, courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()
	var runs []StudentRunRow
	for rows.Next() {
		var item StudentRunRow
		var excludedJSON string
		var instructorID sql.NullInt64
		if err := rows.Scan(
			&item.Run.ID, &item.Run.CourseID, &item.Run.Title, &item.Run.StartDate, &item.Run.EndDate,
			&item.Run.Weeks, &excludedJSON, &item.Run.TestDateCount, &item.Run.EnrollmentOpen,
			&item.Run.Semester, &item.Run.StudyProgram, &item.Run.CourseLevel,
			&instructorID, &item.Run.Status, &item.Sequence,
		); err != nil {
			continue
		}
		json.Unmarshal([]byte(excludedJSON), &item.Run.ExcludedWeeks)
		if instructorID.Valid {
			id := instructorID.Int64
			item.Run.InstructorID = &id
		}
		runs = append(runs, item)
	}
	return runs
}

// loadStudentUnitProgress returns the units a student has finished, and the
// units they have started but not finished, each ordered by running number.
func loadStudentUnitProgress(db *sql.DB, courseID, userID int64) (finished, inProgress []StudentUnitRow) {
	rows, err := db.Query(`
		SELECT u.id, u.course_id, u.running_number, u.title,
		       up.started_at, up.finished_at
		FROM unit_progress up
		JOIN units u ON u.id = up.unit_id
		WHERE up.user_id = ? AND u.course_id = ?
		ORDER BY u.running_number ASC`, userID, courseID)
	if err != nil {
		return nil, nil
	}
	defer rows.Close()
	for rows.Next() {
		var row StudentUnitRow
		if err := rows.Scan(&row.Unit.ID, &row.Unit.CourseID, &row.Unit.RunningNumber, &row.Unit.Title,
			&row.StartedAt, &row.FinishedAt); err != nil {
			continue
		}
		if row.FinishedAt != nil {
			finished = append(finished, row)
		} else if row.StartedAt != nil {
			inProgress = append(inProgress, row)
		}
	}
	return finished, inProgress
}

// loadStudentTestHistory returns every test registration of a student in the
// course, ordered by test date, together with its recorded result (nil when
// none is recorded yet).
func loadStudentTestHistory(db *sql.DB, courseID, userID int64) []TestSittingRow {
	rows, err := db.Query(`
		SELECT t.id, t.course_id, t.running_number, t.title, t.description, t.after_unit_id,
		       td.id, td.course_run_id, td.scheduled_at, td.registration_deadline,
		       tr.id, tr.user_id, tr.test_id, tr.test_date_id, tr.registered_at,
		       res.id, res.attended, res.score, res.passed, res.notes
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		JOIN test_dates td ON td.id = tr.test_date_id
		JOIN course_runs cr ON cr.id = td.course_run_id
		LEFT JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND t.course_id = ? AND cr.status != 'demo'
		ORDER BY td.scheduled_at ASC, tr.id ASC`, userID, courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()
	var sittings []TestSittingRow
	for rows.Next() {
		var row TestSittingRow
		var resID, resAttended, resPassed sql.NullInt64
		var resScore sql.NullFloat64
		var resNotes sql.NullString
		if err := rows.Scan(
			&row.Test.ID, &row.Test.CourseID, &row.Test.RunningNumber, &row.Test.Title, &row.Test.Description, &row.Test.AfterUnitID,
			&row.TestDate.ID, &row.TestDate.CourseRunID, &row.TestDate.ScheduledAt, &row.TestDate.RegistrationDeadline,
			&row.Registration.ID, &row.Registration.UserID, &row.Registration.TestID, &row.Registration.TestDateID, &row.Registration.RegisteredAt,
			&resID, &resAttended, &resScore, &resPassed, &resNotes,
		); err != nil {
			continue
		}
		if resID.Valid {
			res := &models.TestResult{
				ID:                 resID.Int64,
				TestRegistrationID: row.Registration.ID,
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
		sittings = append(sittings, row)
	}
	return sittings
}

// courseRunEnrollmentsURL returns the enrollments page URL for a course run.
func courseRunEnrollmentsURL(slug string, runID int64) string {
	return "/courses/" + slug + "/instructor/courseruns/" + strconv.FormatInt(runID, 10) + "/enrollments/"
}

// courseRunOverviewURL returns the overview page URL for a course run.
func courseRunOverviewURL(slug string, runID int64) string {
	return "/courses/" + slug + "/instructor/courseruns/" + strconv.FormatInt(runID, 10) + "/overview/"
}

// CourseRunEnrollments shows a run's enrollments page: who is enrolled, who can
// be enrolled, and per-participant removal. Anyone may view the page; the
// mutating controls are shown only to an instructor of the course or a staff
// user, and everyone else is told why.
func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu, canManage := loadCourseForRunView(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		type EnrolledRow struct {
			User         models.User
			EnrollmentID int64
			// MoveTargets are the course's other runs this participant is not
			// already enrolled in; empty when the participant holds every run.
			MoveTargets []models.CourseRun
		}
		rows, err := db.Query(`
			SELECT cre.id, u.id, u.email, u.username, u.first_name, u.last_name
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.course_run_id = ?
			ORDER BY u.last_name, u.first_name, u.username`, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var enrolled []EnrolledRow
		for rows.Next() {
			var e EnrolledRow
			if err := rows.Scan(&e.EnrollmentID, &e.User.ID, &e.User.Email, &e.User.Username, &e.User.FirstName, &e.User.LastName); err != nil {
				continue
			}
			enrolled = append(enrolled, e)
		}
		rows.Close()

		// Compute the move destinations for each enrolled participant: the
		// course's other runs they are not already enrolled in. Never the run
		// they are being moved from, never a run they already hold. These feed
		// only the move control, so they are skipped for non-managers.
		if canManage {
			moveTargets := make(map[int64][]models.CourseRun)
			for _, e := range enrolled {
				tRows, err := db.Query(`
					SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date,
					       cr.weeks, cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
					       cr.semester, cr.study_program, cr.course_level, cr.instructor_id, cr.status
					FROM course_runs cr
					WHERE cr.course_id = ? AND cr.id != ?
					  AND cr.id NOT IN (SELECT course_run_id FROM course_run_enrollments WHERE user_id = ?)
					ORDER BY cr.title ASC`, course.ID, runID, e.User.ID)
				if err != nil {
					http.Error(w, "db error", http.StatusInternalServerError)
					return
				}
				var targets []models.CourseRun
				for tRows.Next() {
					var cr models.CourseRun
					var excludedJSON string
					var instructorID sql.NullInt64
					if err := tRows.Scan(
						&cr.ID, &cr.CourseID, &cr.Title, &cr.StartDate, &cr.EndDate,
						&cr.Weeks, &excludedJSON, &cr.TestDateCount, &cr.EnrollmentOpen,
						&cr.Semester, &cr.StudyProgram, &cr.CourseLevel, &instructorID, &cr.Status,
					); err != nil {
						continue
					}
					_ = json.Unmarshal([]byte(excludedJSON), &cr.ExcludedWeeks)
					if instructorID.Valid {
						id := instructorID.Int64
						cr.InstructorID = &id
					}
					targets = append(targets, cr)
				}
				tRows.Close()
				moveTargets[e.User.ID] = targets
			}
			for i := range enrolled {
				enrolled[i].MoveTargets = moveTargets[enrolled[i].User.ID]
			}
		}

		type AvailableRow struct {
			CourseUserID int64
			Username     string
			Email        string
		}
		availRows, err := db.Query(`
			SELECT cu.id, u.username, u.email
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.is_participant = 1
			  AND u.id NOT IN (SELECT user_id FROM course_run_enrollments WHERE course_run_id = ?)
			ORDER BY u.username ASC`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer availRows.Close()
		var available []AvailableRow
		for availRows.Next() {
			var a AvailableRow
			if err := availRows.Scan(&a.CourseUserID, &a.Username, &a.Email); err != nil {
				continue
			}
			available = append(available, a)
		}

		tmpl.Render(w, "courses/course_run_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":           run,
				"Enrolled":      enrolled,
				"Available":     available,
				"CanManage":     canManage,
				"ManageMessage": manageMessage,
			},
		})
	}
}

// CourseRunEnrollmentsPost enrolls a course participant in the run.
func CourseRunEnrollmentsPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, _ := requireEnrollmentManager(w, r, db, slug, courseRunEnrollmentsURL(slug, runID))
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
		courseUserID, _ := strconv.ParseInt(r.FormValue("course_user_id"), 10, 64)
		if courseUserID == 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Select a participant to enroll."})
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}

		// The selected course-user must be a participant of this course.
		var userID int64
		var username string
		err = db.QueryRow(`
			SELECT cu.user_id, u.username
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.id = ? AND cu.course_id = ? AND cu.is_participant = 1`,
			courseUserID, course.ID).Scan(&userID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid participant."})
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}

		var existing int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			userID, runID).Scan(&existing)
		if existing > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Already enrolled."})
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}

		var seq int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ?`, runID).Scan(&seq)
		if _, err := db.Exec(`
			INSERT INTO course_run_enrollments (user_id, course_run_id, sequence)
			VALUES (?, ?, ?)`, userID, runID, seq+1); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll participant."})
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, run.Title)})
		http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
	}
}

// CourseRunEnrollmentRemove removes a participant from a run.
func CourseRunEnrollmentRemove(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		enrollmentIDStr := r.PathValue("enrollmentID")
		enrollmentID, _ := strconv.ParseInt(enrollmentIDStr, 10, 64)

		course, _ := requireEnrollmentManager(w, r, db, slug, courseRunEnrollmentsURL(slug, runID))
		if course == nil {
			return
		}

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		var username string
		err = db.QueryRow(`
			SELECT u.username
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.id = ? AND cre.course_run_id = ?`, enrollmentID, runID).Scan(&username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Enrollment not found."})
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}

		if _, err := db.Exec(`DELETE FROM course_run_enrollments WHERE id = ?`, enrollmentID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not remove participant."})
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, run.Title)})
		http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
	}
}

// CourseRunEnrollmentMove moves a participant from one run to another. The
// source enrollment is deleted and a new enrollment in the target run is
// created. Test registrations and results are untouched, so the participant's
// per-test results and aggregate counts read identically before and after.
func CourseRunEnrollmentMove(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		enrollmentIDStr := r.PathValue("enrollmentID")
		enrollmentID, _ := strconv.ParseInt(enrollmentIDStr, 10, 64)

		course, _ := requireEnrollmentManager(w, r, db, slug, courseRunEnrollmentsURL(slug, runID))
		if course == nil {
			return
		}

		var err error
		if _, err := loadCourseRun(db, runID, course.ID); err != nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		targetRunID, _ := strconv.ParseInt(r.FormValue("target_run_id"), 10, 64)

		// Load the enrollment being moved.
		var userID int64
		var username string
		err = db.QueryRow(`
			SELECT cre.user_id, u.username
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.id = ? AND cre.course_run_id = ?`, enrollmentID, runID).Scan(&userID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Enrollment not found."})
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}

		// Load the target run and verify it belongs to the course.
		targetRun, err := loadCourseRun(db, targetRunID, course.ID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid target run."})
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}

		// The destination must not be the run being left, and the participant
		// must not already hold an enrollment in it.
		var existing int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			userID, targetRunID).Scan(&existing)
		if targetRunID == runID || existing > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant is already enrolled in that run."})
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}

		tx, err := db.Begin()
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer tx.Rollback()

		if _, err := tx.Exec(`DELETE FROM course_run_enrollments WHERE id = ?`, enrollmentID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not move participant."})
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}

		var seq int
		tx.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ?`, targetRunID).Scan(&seq)
		if _, err := tx.Exec(`
			INSERT INTO course_run_enrollments (user_id, course_run_id, sequence)
			VALUES (?, ?, ?)`, userID, targetRunID, seq+1); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not move participant."})
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}

		if err := tx.Commit(); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not move participant."})
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s to %s.", username, targetRun.Title)})
		http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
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

		if removeExisting {
			// Delete test dates with no registrations
			db.Exec(`
				DELETE FROM test_dates WHERE course_run_id = ? AND id NOT IN (
					SELECT test_date_id FROM test_registrations
				)`, runID)
		}

		// Parse skip dates
		skipSet := make(map[string]bool)
		if skipDatesStr != "" {
			for _, d := range splitComma(skipDatesStr) {
				skipSet[d] = true
			}
		}

		generated, err := generateTestDates(db, &run, firstDateStr, firstTimeStr, intervalWeeksStr, numberOfTestsStr, skipSet)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: err.Error()})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/create-test-dates/", http.StatusFound)
			return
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

// loadCourseTests loads all tests of a course ordered by running number.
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

// loadCourseParticipants loads the course's participants ordered by username.
func loadCourseParticipants(db *sql.DB, courseID int64) ([]models.User, error) {
	rows, err := db.Query(`
		SELECT u.id, u.email, u.username, u.first_name, u.last_name
		FROM course_users cu
		JOIN users u ON u.id = cu.user_id
		WHERE cu.course_id = ? AND cu.is_participant = 1
		ORDER BY u.username ASC`, courseID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var users []models.User
	for rows.Next() {
		var u models.User
		if err := rows.Scan(&u.ID, &u.Email, &u.Username, &u.FirstName, &u.LastName); err != nil {
			return nil, err
		}
		users = append(users, u)
	}
	return users, rows.Err()
}

// recordResultsURL returns the record-results page URL for a test date.
func recordResultsURL(slug string, testDateID int64) string {
	return "/courses/" + slug + "/instructor/test-dates/" + strconv.FormatInt(testDateID, 10) + "/results/"
}

// RegistrationRow is one row of the record-results grid: a test registration
// with its participant, the test it is currently for, and the participant's
// next not-yet-passed test (0 when they have passed every test), which the
// change-test control offers as its default.
type RegistrationRow struct {
	Reg        models.TestRegistration
	User       models.User
	Test       models.Test
	Result     *models.TestResult
	NextTestID int64
}

// ParticipantChoice is an option of the add-walk-in participant select: a course
// participant plus their next not-yet-passed test (0 when they have passed every
// test), which the add control's test select defaults to.
type ParticipantChoice struct {
	User       models.User
	NextTestID int64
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

		rows, err := db.Query(`
			SELECT tr.id, tr.user_id, tr.test_id, tr.test_date_id,
			       u.id, u.email, u.username, u.first_name, u.last_name,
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
				&row.User.ID, &row.User.Email, &row.User.Username, &row.User.FirstName, &row.User.LastName,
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
		rows.Close()
		if err := rows.Err(); err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		tests, err := loadCourseTests(db, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		participants, err := loadCourseParticipants(db, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		pc := services.NewProgressCalculator(db, *course)
		choices := make([]ParticipantChoice, 0, len(participants))
		for _, p := range participants {
			next, err := pc.NextNotPassedTest(p.ID)
			if err != nil {
				continue
			}
			var nextID int64
			if next != nil {
				nextID = next.ID
			}
			choices = append(choices, ParticipantChoice{User: p, NextTestID: nextID})
		}

		for i := range registrations {
			next, err := pc.NextNotPassedTest(registrations[i].User.ID)
			if err != nil {
				continue
			}
			if next != nil {
				registrations[i].NextTestID = next.ID
			}
		}

		// The add control's test select defaults to the first participant's next
		// not-yet-passed test; the participant select starts on that participant.
		var addDefaultTestID int64
		if len(choices) > 0 {
			addDefaultTestID = choices[0].NextTestID
		}

		tmpl.Render(w, "courses/record_test_results.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"TestDate":          td,
				"Registrations":     registrations,
				"Tests":             tests,
				"Participants":      choices,
				"AddDefaultTestID":  addDefaultTestID,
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

		type resultInput struct {
			regID    int64
			attended bool
			score    *float64
			passed   *bool
			notes    string
		}

		// Validate every score up front so that an out-of-range value rejects
		// the whole submission rather than silently saving some rows.
		var inputs []resultInput
		invalidCount := 0
		for _, regID := range regIDs {
			key := strconv.FormatInt(regID, 10)
			attended := r.FormValue("attended_"+key) == "1"
			scoreStr := r.FormValue("score_"+key)
			passedStr := r.FormValue("passed_"+key)
			notes := r.FormValue("notes_"+key)

			var score *float64
			if scoreStr != "" {
				v, err := strconv.ParseFloat(scoreStr, 64)
				if err != nil || v < 0 || v > 100 {
					invalidCount++
				} else {
					score = &v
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

			inputs = append(inputs, resultInput{
				regID:    regID,
				attended: attended,
				score:    score,
				passed:   passed,
				notes:    notes,
			})
		}

		if invalidCount > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("Score must be a number between 0 and 100. %d invalid score(s) were not saved.", invalidCount)})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
			return
		}

		for _, input := range inputs {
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
				input.regID, boolToInt(input.attended), input.score, input.passed, input.notes, user.ID)
			if err != nil {
				// Log but continue
				_ = err
			}
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Results saved."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
	}
}

// RecordTestResultsAddWalkin registers a participant of the course for a test on
// this test date from the record-results page. It is a correction tool and is
// never blocked by a registration deadline or by the test date being in the past,
// and it never creates a score or pass/fail. The test is the one chosen by the
// instructor or, when none is chosen, the participant's next not-yet-passed test.
func RecordTestResultsAddWalkin(db *sql.DB) http.HandlerFunc {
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

		// Verify the test date belongs to this course.
		var runCourseID int64
		err := db.QueryRow(`
			SELECT cr.course_id FROM test_dates td
			JOIN course_runs cr ON cr.id = td.course_run_id
			WHERE td.id = ?`, testDateID).Scan(&runCourseID)
		if err != nil || runCourseID != course.ID {
			http.NotFound(w, r)
			return
		}

		userID, _ := strconv.ParseInt(r.FormValue("participant_id"), 10, 64)
		testID, _ := strconv.ParseInt(r.FormValue("test_id"), 10, 64)

		// The chosen user must be a participant of the course.
		var username string
		err = db.QueryRow(`
			SELECT u.username
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.is_participant = 1 AND u.id = ?`,
			course.ID, userID).Scan(&username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid participant."})
			http.Redirect(w, r, recordResultsURL(slug, testDateID), http.StatusFound)
			return
		}

		test, msg := resolveRegistrationTest(db, *course, userID, testID)
		if msg != "" {
			SetFlash(w, FlashMessage{Type: "error", Message: msg})
			http.Redirect(w, r, recordResultsURL(slug, testDateID), http.StatusFound)
			return
		}

		// Refuse a duplicate: the same participant and test on this date.
		var existing int
		db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE user_id = ? AND test_id = ? AND test_date_id = ?`,
			userID, test.ID, testDateID).Scan(&existing)
		if existing > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already registered for %s on this date.", username, test.Title)})
			http.Redirect(w, r, recordResultsURL(slug, testDateID), http.StatusFound)
			return
		}

		if _, err := db.Exec(`
			INSERT INTO test_registrations (user_id, test_id, test_date_id)
			VALUES (?, ?, ?)`, userID, test.ID, testDateID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not register participant."})
			http.Redirect(w, r, recordResultsURL(slug, testDateID), http.StatusFound)
			return
		}

		services.LogActivity(db, user.ID, course.ID, "TEST_REGISTER", "test", test.ID, nil)
		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Registered %s for %s.", username, test.Title)})
		http.Redirect(w, r, recordResultsURL(slug, testDateID), http.StatusFound)
	}
}

// RecordTestResultsChangeTest changes which test a registration on this test date
// is for. The registration stays on the same date; only the test changes. Like
// the add-walk-in control it is never blocked by a deadline or a past date, it
// never creates or overwrites a score or pass/fail, and it leaves any already
// recorded result (attendance, score, pass/fail, note) on the registration intact.
func RecordTestResultsChangeTest(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		testDateIDStr := r.PathValue("id")
		testDateID, _ := strconv.ParseInt(testDateIDStr, 10, 64)
		registrationIDStr := r.PathValue("registrationID")
		registrationID, _ := strconv.ParseInt(registrationIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		// Load the registration, verifying it belongs to this course's test date.
		var userID int64
		var username string
		err := db.QueryRow(`
			SELECT tr.user_id, u.username
			FROM test_registrations tr
			JOIN users u ON u.id = tr.user_id
			JOIN test_dates td ON td.id = tr.test_date_id
			JOIN course_runs cr ON cr.id = td.course_run_id
			WHERE tr.id = ? AND tr.test_date_id = ? AND cr.course_id = ?`,
			registrationID, testDateID, course.ID).Scan(&userID, &username)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		testID, _ := strconv.ParseInt(r.FormValue("change_test_id"), 10, 64)

		test, msg := resolveRegistrationTest(db, *course, userID, testID)
		if msg != "" {
			SetFlash(w, FlashMessage{Type: "error", Message: msg})
			http.Redirect(w, r, recordResultsURL(slug, testDateID), http.StatusFound)
			return
		}

		// Refuse moving into a registration that already exists for this date,
		// other than the registration being changed.
		var existing int
		db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE user_id = ? AND test_id = ? AND test_date_id = ? AND id != ?`,
			userID, test.ID, testDateID, registrationID).Scan(&existing)
		if existing > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already registered for %s on this date.", username, test.Title)})
			http.Redirect(w, r, recordResultsURL(slug, testDateID), http.StatusFound)
			return
		}

		if _, err := db.Exec(`UPDATE test_registrations SET test_id = ? WHERE id = ?`, test.ID, registrationID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not change test."})
			http.Redirect(w, r, recordResultsURL(slug, testDateID), http.StatusFound)
			return
		}

		services.LogActivity(db, user.ID, course.ID, "TEST_CHANGE", "test", test.ID, nil)
		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s's registration to %s.", username, test.Title)})
		http.Redirect(w, r, recordResultsURL(slug, testDateID), http.StatusFound)
	}
}

// resolveRegistrationTest picks the test a registration correction applies to:
// the explicitly chosen test when the instructor picked one, otherwise the
// participant's next not-yet-passed test. When no test is chosen and the
// participant has no next not-yet-passed test (they have passed every test), it
// returns an error message telling the instructor to choose one explicitly.
func resolveRegistrationTest(db *sql.DB, course models.Course, userID, testID int64) (*models.Test, string) {
	if testID != 0 {
		var t models.Test
		err := db.QueryRow(`
			SELECT id, course_id, running_number, title, description, after_unit_id
			FROM tests WHERE id = ? AND course_id = ?`, testID, course.ID).Scan(
			&t.ID, &t.CourseID, &t.RunningNumber, &t.Title, &t.Description, &t.AfterUnitID)
		if err != nil {
			return nil, "Invalid test."
		}
		return &t, ""
	}

	pc := services.NewProgressCalculator(db, course)
	next, err := pc.NextNotPassedTest(userID)
	if err != nil || next == nil {
		return nil, "This participant has passed every test; choose a test."
	}
	return next, ""
}

// FormatScore formats a percentage score for display, rounding to two decimal
// places and stripping trailing zeros ("75", "92.5", "71.67").
func FormatScore(v float64) string {
	rounded := math.Round(v*100) / 100
	return strconv.FormatFloat(rounded, 'f', -1, 64)
}

func nullFloatToStr(n sql.NullFloat64) string {
	if !n.Valid {
		return ""
	}
	return FormatScore(n.Float64)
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
