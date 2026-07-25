package handlers

import (
	"database/sql"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"net/http"
	"regexp"
	"sort"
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

// requireInstructorOrStaff is like requireInstructor but also admits any
// staff user of the application, regardless of their role in this specific
// course. Course-run management has no fine-grained per-run access control
// yet: any instructor of the course, or any staff user, may create or edit
// any run of that course.
func requireInstructorOrStaff(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil
	}
	if user.IsStaff {
		return course, cu
	}
	if cu == nil || !cu.IsInstructor {
		http.Error(w, "forbidden", http.StatusForbidden)
		return nil, nil
	}
	return course, cu
}

// courseRunColumns is the column list matching scanCourseRun's scan order.
const courseRunColumns = `id, course_id, title, semester, study_program, course_level,
	       instructor_id, status, start_date, end_date, weeks, excluded_weeks,
	       test_date_count, enrollment_open`

// rowScanner is satisfied by both *sql.Row and *sql.Rows.
type rowScanner interface {
	Scan(dest ...any) error
}

// scanCourseRun scans a row selected with courseRunColumns into a CourseRun.
func scanCourseRun(s rowScanner) (*models.CourseRun, error) {
	var run models.CourseRun
	var excludedJSON string
	var semester, studyProgram, courseLevel sql.NullString
	var instructorID sql.NullInt64
	err := s.Scan(
		&run.ID, &run.CourseID, &run.Title, &semester, &studyProgram, &courseLevel,
		&instructorID, &run.Status, &run.StartDate, &run.EndDate, &run.Weeks,
		&excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
	)
	if err != nil {
		return nil, err
	}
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
	json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
	return &run, nil
}

var semesterFormatRe = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

// validSemester checks the semester format rule. A Demo run is exempt
// (Requirement 7); an unset semester is always fine — it just leaves the
// run flagged Needs review.
func validSemester(semester, status string) bool {
	if semester == "" || status == "demo" {
		return true
	}
	return semesterFormatRe.MatchString(semester)
}

// courseRunCandidateInstructors returns every staff user of the application
// together with every instructor of the course (Requirement 6), plus —
// if given — a currently assigned instructor ID that must always be among
// the options even if they no longer qualify under either rule.
func courseRunCandidateInstructors(db *sql.DB, courseID int64, currentInstructorID *int64) ([]models.User, error) {
	rows, err := db.Query(`
		SELECT DISTINCT u.id, u.username
		FROM users u
		LEFT JOIN course_users cu ON cu.user_id = u.id AND cu.course_id = ? AND cu.is_instructor = 1
		WHERE u.is_staff = 1 OR cu.is_instructor = 1
		ORDER BY u.username`, courseID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var candidates []models.User
	haveCurrent := false
	for rows.Next() {
		var u models.User
		if err := rows.Scan(&u.ID, &u.Username); err != nil {
			continue
		}
		if currentInstructorID != nil && u.ID == *currentInstructorID {
			haveCurrent = true
		}
		candidates = append(candidates, u)
	}
	if currentInstructorID != nil && !haveCurrent {
		var u models.User
		if err := db.QueryRow(`SELECT id, username FROM users WHERE id = ?`, *currentInstructorID).Scan(&u.ID, &u.Username); err == nil {
			candidates = append(candidates, u)
		}
	}
	return candidates, nil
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

// ManageCourseRuns shows the course runs list: every run of the course by
// default, narrowed by an optional status filter and instructor scope.
func ManageCourseRuns(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructorOrStaff(w, r, db, slug)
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

		query := `SELECT ` + courseRunColumns + ` FROM course_runs WHERE course_id = ?`
		args := []any{course.ID}
		if statusFilter != "all" {
			query += ` AND status = ?`
			args = append(args, statusFilter)
		}
		if scope == "mine" {
			query += ` AND instructor_id = ?`
			args = append(args, user.ID)
		}

		rows, err := db.Query(query, args...)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type RunItem struct {
			Run             *models.CourseRun
			Instructor      *models.User
			EnrollmentCount int
			TestDateCount   int
		}
		var runItems []RunItem
		for rows.Next() {
			run, err := scanCourseRun(rows)
			if err != nil {
				continue
			}
			item := RunItem{Run: run}
			if run.InstructorID != nil {
				var u models.User
				if err := db.QueryRow(`SELECT id, username FROM users WHERE id = ?`, *run.InstructorID).Scan(&u.ID, &u.Username); err == nil {
					item.Instructor = &u
				}
			}
			db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ?`, run.ID).Scan(&item.EnrollmentCount)
			db.QueryRow(`SELECT COUNT(*) FROM test_dates WHERE course_run_id = ?`, run.ID).Scan(&item.TestDateCount)
			runItems = append(runItems, item)
		}

		// Sort: semester descending (unset last), then study program
		// ascending, then course level ascending.
		sort.SliceStable(runItems, func(i, j int) bool {
			a, b := runItems[i].Run, runItems[j].Run
			if (a.Semester == nil) != (b.Semester == nil) {
				return a.Semester != nil
			}
			if a.Semester != nil && *a.Semester != *b.Semester {
				return *a.Semester > *b.Semester
			}
			aSP, bSP := "", ""
			if a.StudyProgram != nil {
				aSP = *a.StudyProgram
			}
			if b.StudyProgram != nil {
				bSP = *b.StudyProgram
			}
			if aSP != bSP {
				return aSP < bSP
			}
			aCL, bCL := "", ""
			if a.CourseLevel != nil {
				aCL = *a.CourseLevel
			}
			if b.CourseLevel != nil {
				bCL = *b.CourseLevel
			}
			return aCL < bCL
		})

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

// CourseRunCreateForm shows the form for creating a new course run.
func CourseRunCreateForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}

		candidates, err := courseRunCandidateInstructors(db, course.ID, nil)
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
				"Mode":       "create",
				"Run":        &models.CourseRun{Status: "active", Weeks: 12, TestDateCount: 6},
				"Candidates": candidates,
			},
		})
	}
}

// CourseRunCreatePost creates a new course run.
func CourseRunCreatePost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")

		course, _ := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}
		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		fields, ok := parseCourseRunForm(r)
		if !ok {
			SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new/", http.StatusFound)
			return
		}

		_, err := db.Exec(`
			INSERT INTO course_runs (course_id, title, semester, study_program, course_level, instructor_id,
			                          status, start_date, end_date, weeks, excluded_weeks, test_date_count)
			VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
			course.ID, fields.title, fields.semester, fields.studyProgram, fields.courseLevel, fields.instructorID,
			fields.status, fields.startDate, fields.endDate, fields.weeks, fields.excludedWeeksJSON, fields.testDateCount)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
	}
}

// CourseRunEditForm shows the form for editing an existing course run.
func CourseRunEditForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := scanCourseRun(db.QueryRow(`SELECT `+courseRunColumns+` FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID))
		if err != nil {
			http.NotFound(w, r)
			return
		}

		candidates, err := courseRunCandidateInstructors(db, course.ID, run.InstructorID)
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
				"Mode":       "edit",
				"Run":        run,
				"Candidates": candidates,
			},
		})
	}
}

// CourseRunEditPost saves changes to an existing course run.
func CourseRunEditPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, _ := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}
		var exists int64
		if err := db.QueryRow(`SELECT id FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(&exists); err != nil {
			http.NotFound(w, r)
			return
		}
		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		fields, ok := parseCourseRunForm(r)
		if !ok {
			SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit/", http.StatusFound)
			return
		}

		_, err := db.Exec(`
			UPDATE course_runs SET title = ?, semester = ?, study_program = ?, course_level = ?, instructor_id = ?,
			       status = ?, start_date = ?, end_date = ?, weeks = ?, excluded_weeks = ?, test_date_count = ?
			WHERE id = ?`,
			fields.title, fields.semester, fields.studyProgram, fields.courseLevel, fields.instructorID,
			fields.status, fields.startDate, fields.endDate, fields.weeks, fields.excludedWeeksJSON, fields.testDateCount,
			runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
	}
}

// courseRunFormFields holds the parsed, ready-to-persist values from the
// course-run create/edit form.
type courseRunFormFields struct {
	title             string
	semester          *string
	studyProgram      *string
	courseLevel       *string
	instructorID      *int64
	status            string
	startDate         string
	endDate           string
	weeks             int
	excludedWeeksJSON string
	testDateCount     int
}

// parseCourseRunForm reads and validates the course-run create/edit form.
// ok is false only when the semester format rule (Requirement 7) is violated.
func parseCourseRunForm(r *http.Request) (courseRunFormFields, bool) {
	var f courseRunFormFields
	f.title = r.FormValue("title")
	f.status = r.FormValue("status")
	if f.status != "completed" && f.status != "demo" {
		f.status = "active"
	}

	semester := trimSpace(r.FormValue("semester"))
	if !validSemester(semester, f.status) {
		return f, false
	}
	if semester != "" {
		f.semester = &semester
	}

	if v := r.FormValue("study_program"); v != "" {
		f.studyProgram = &v
	}
	if v := r.FormValue("course_level"); v != "" {
		f.courseLevel = &v
	}
	if v := r.FormValue("instructor"); v != "" {
		if id, err := strconv.ParseInt(v, 10, 64); err == nil {
			f.instructorID = &id
		}
	}

	f.startDate = r.FormValue("start_date")
	f.endDate = r.FormValue("end_date")

	f.weeks, _ = strconv.Atoi(r.FormValue("weeks"))
	if f.weeks <= 0 {
		f.weeks = 12
	}
	f.testDateCount, _ = strconv.Atoi(r.FormValue("test_date_count"))
	if f.testDateCount <= 0 {
		f.testDateCount = 6
	}

	var excluded models.ExcludedWeeks
	if v := trimSpace(r.FormValue("excluded_weeks")); v != "" {
		for _, part := range splitComma(v) {
			if n, err := strconv.Atoi(part); err == nil {
				excluded = append(excluded, n)
			}
		}
	}
	excludedJSON, _ := json.Marshal(excluded)
	f.excludedWeeksJSON = string(excludedJSON)

	return f, true
}

// CourseRunSchedule shows the week grid for a course run.
func CourseRunSchedule(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := scanCourseRun(db.QueryRow(`SELECT `+courseRunColumns+` FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID))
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

// CourseRunTestDates shows a run's test dates: existing dates (with actions
// to record results and export registrations) and the form to generate more.
func CourseRunTestDates(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := scanCourseRun(db.QueryRow(`SELECT `+courseRunColumns+` FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID))
		if err != nil {
			http.NotFound(w, r)
			return
		}

		type TestDateItem struct {
			TestDate          models.TestDate
			RegistrationCount int
		}
		var existing []TestDateItem
		tdRows, _ := db.Query(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at`, runID)
		if tdRows != nil {
			for tdRows.Next() {
				var td TestDateItem
				tdRows.Scan(&td.TestDate.ID, &td.TestDate.CourseRunID, &td.TestDate.ScheduledAt, &td.TestDate.RegistrationDeadline)
				db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ?`, td.TestDate.ID).Scan(&td.RegistrationCount)
				existing = append(existing, td)
			}
			tdRows.Close()
		}

		tmpl.Render(w, "courses/course_run_testdates.html", PageData{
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

// CourseRunGenerateTestDates saves newly generated test dates for a run.
func CourseRunGenerateTestDates(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, _ := requireInstructorOrStaff(w, r, db, slug)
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

		testDatesURL := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/testdates/"

		if firstDateStr == "" || firstTimeStr == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "First date and time are required."})
			http.Redirect(w, r, testDatesURL, http.StatusFound)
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
			http.Redirect(w, r, testDatesURL, http.StatusFound)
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
		http.Redirect(w, r, testDatesURL, http.StatusFound)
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

		course, _ := requireInstructorOrStaff(w, r, db, slug)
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

		course, cu := requireInstructorOrStaff(w, r, db, slug)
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

// RecordTestResultsPost saves test results.
func RecordTestResultsPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		testDateIDStr := r.PathValue("id")
		testDateID, _ := strconv.ParseInt(testDateIDStr, 10, 64)

		course, _ := requireInstructorOrStaff(w, r, db, slug)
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
			passedStr := r.FormValue("passed_"+key)
			notes := r.FormValue("notes_"+key)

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
