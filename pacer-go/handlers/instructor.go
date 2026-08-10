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

// requireInstructor checks that the current user is an instructor for the course.
// Returns course and courseUser or writes error and returns nil, nil.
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

// CourseRunListItem is one row in the run management table.
type CourseRunListItem struct {
	Run             models.CourseRun
	EnrollmentCount int
	TestDateCount   int
}

// ManageCourseRuns shows the sortable, filterable course runs list.
func ManageCourseRuns(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		status := strings.ToLower(r.URL.Query().Get("status"))
		scope := r.URL.Query().Get("scope")
		query := `SELECT cr.id, cr.course_id, cr.title, cr.semester, cr.study_program,
			cr.course_level, cr.instructor_id, COALESCE(u.username, ''), cr.status,
			cr.start_date, cr.end_date, cr.weeks, cr.excluded_weeks, cr.test_date_count,
			cr.enrollment_open,
			(SELECT COUNT(*) FROM test_dates td WHERE td.course_run_id = cr.id),
			(SELECT COUNT(*) FROM course_run_enrollments e WHERE e.course_run_id = cr.id)
		FROM course_runs cr LEFT JOIN users u ON u.id = cr.instructor_id
		WHERE cr.course_id = ?`
		args := []any{course.ID}
		if status == "active" || status == "completed" || status == "demo" {
			query += ` AND cr.status = ?`
			args = append(args, status)
		}
		if scope == "my" {
			query += ` AND cr.instructor_id = ?`
			args = append(args, user.ID)
		}
		query += ` ORDER BY CASE WHEN cr.semester IS NULL OR cr.semester = '' THEN 1 ELSE 0 END,
			cr.semester DESC, COALESCE(cr.study_program, '') ASC, COALESCE(cr.course_level, '') ASC`
		rows, err := db.Query(query, args...)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()
		var items []CourseRunListItem
		for rows.Next() {
			var item CourseRunListItem
			var semester, program, level sql.NullString
			var instructor sql.NullInt64
			var excluded string
			if err := rows.Scan(&item.Run.ID, &item.Run.CourseID, &item.Run.Title, &semester,
				&program, &level, &instructor, &item.Run.InstructorUsername, &item.Run.Status,
				&item.Run.StartDate, &item.Run.EndDate, &item.Run.Weeks, &excluded,
				&item.Run.TestDateCount, &item.Run.EnrollmentOpen, &item.TestDateCount,
				&item.EnrollmentCount); err != nil {
				continue
			}
			if semester.Valid {
				item.Run.Semester = &semester.String
			}
			if program.Valid {
				item.Run.StudyProgram = &program.String
			}
			if level.Valid {
				item.Run.CourseLevel = &level.String
			}
			if instructor.Valid {
				item.Run.InstructorID = &instructor.Int64
			}
			json.Unmarshal([]byte(excluded), &item.Run.ExcludedWeeks)
			items = append(items, item)
		}
		tmpl.Render(w, "courses/manage_course_runs.html", PageData{User: user, Course: course,
			CourseUser: cu, Flash: ConsumeFlash(w, r), ActiveTab: "instructor", Data: map[string]any{
				"CourseRuns": items, "StatusFilter": status, "Scope": scope,
			}})
	}
}

type instructorOption struct {
	ID       int64
	Username string
}

type courseRunFormData struct {
	Run           models.CourseRun
	ExcludedWeeks string
	Instructors   []instructorOption
	Error         string
	IsEdit        bool
}

func loadInstructorOptions(db *sql.DB, courseID int64, current *int64) []instructorOption {
	rows, err := db.Query(`SELECT DISTINCT u.id, u.username FROM users u
		LEFT JOIN course_users cu ON cu.user_id=u.id AND cu.course_id=?
		WHERE u.is_active=1 AND (u.is_staff=1 OR cu.is_instructor=1 OR u.id=?)
		ORDER BY u.username`, courseID, current)
	if err != nil {
		return nil
	}
	defer rows.Close()
	var result []instructorOption
	for rows.Next() {
		var o instructorOption
		if rows.Scan(&o.ID, &o.Username) == nil {
			result = append(result, o)
		}
	}
	return result
}

func scanCourseRun(row *sql.Row, run *models.CourseRun) error {
	var semester, program, level sql.NullString
	var instructor sql.NullInt64
	var excluded string
	err := row.Scan(&run.ID, &run.CourseID, &run.Title, &semester, &program, &level, &instructor, &run.Status,
		&run.StartDate, &run.EndDate, &run.Weeks, &excluded, &run.TestDateCount, &run.EnrollmentOpen)
	if semester.Valid {
		run.Semester = &semester.String
	}
	if program.Valid {
		run.StudyProgram = &program.String
	}
	if level.Valid {
		run.CourseLevel = &level.String
	}
	if instructor.Valid {
		run.InstructorID = &instructor.Int64
	}
	json.Unmarshal([]byte(excluded), &run.ExcludedWeeks)
	return err
}

func renderCourseRunForm(w http.ResponseWriter, tmpl TemplateRenderer, user *models.User, course *models.Course, cu *models.CourseUser, data courseRunFormData) {
	tmpl.Render(w, "courses/course_run_form.html", PageData{User: user, Course: course, CourseUser: cu,
		ActiveTab: "instructor", Data: map[string]any{"Form": data}})
}

var semesterPattern = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

func parseCourseRunForm(r *http.Request, run *models.CourseRun) (string, bool) {
	if err := r.ParseForm(); err != nil {
		return "Invalid form.", false
	}
	run.Title = r.FormValue("title")
	semester := r.FormValue("semester")
	program := r.FormValue("study_program")
	level := r.FormValue("course_level")
	run.Semester = &semester
	run.StudyProgram = &program
	run.CourseLevel = &level
	run.Status = r.FormValue("status")
	if run.Status == "" {
		run.Status = "active"
	}
	if run.Status != "active" && run.Status != "completed" && run.Status != "demo" {
		return "Invalid status.", false
	}
	if run.Status != "demo" && !semesterPattern.MatchString(semester) {
		return "Semester must look like 2026-WS or 2026-SS.", false
	}
	if program != "BIF" && program != "BWI" {
		return "Invalid study program.", false
	}
	if level != "PRO-1" && level != "PRO-2" {
		return "Invalid course level.", false
	}
	id, err := strconv.ParseInt(r.FormValue("instructor"), 10, 64)
	if err != nil {
		return "Instructor is required.", false
	}
	run.InstructorID = &id
	run.StartDate = r.FormValue("start_date")
	run.EndDate = r.FormValue("end_date")
	if _, err = time.Parse("2006-01-02", run.StartDate); err != nil {
		return "Start date is required.", false
	}
	if _, err = time.Parse("2006-01-02", run.EndDate); err != nil {
		return "End date is required.", false
	}
	run.Weeks, _ = strconv.Atoi(r.FormValue("weeks"))
	if run.Weeks < 1 {
		run.Weeks = 12
	}
	run.TestDateCount, _ = strconv.Atoi(r.FormValue("test_date_count"))
	if run.TestDateCount < 1 {
		run.TestDateCount = 6
	}
	run.ExcludedWeeks = nil
	for _, part := range strings.Split(r.FormValue("excluded_weeks"), ",") {
		if n, e := strconv.Atoi(strings.TrimSpace(part)); e == nil && n > 0 {
			run.ExcludedWeeks = append(run.ExcludedWeeks, n)
		}
	}
	if strings.TrimSpace(run.Title) == "" {
		return "Title is required.", false
	}
	return "", true
}

func NewCourseRun(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		course, cu := requireInstructor(w, r, db, r.PathValue("slug"))
		if course == nil {
			return
		}
		run := models.CourseRun{Status: "active", Weeks: 12, TestDateCount: 6}
		if r.Method == http.MethodPost {
			message, ok := parseCourseRunForm(r, &run)
			if ok {
				excluded, _ := json.Marshal(run.ExcludedWeeks)
				_, err := db.Exec(`INSERT INTO course_runs
				(course_id,title,semester,study_program,course_level,instructor_id,status,start_date,end_date,weeks,excluded_weeks,test_date_count)
				VALUES (?,?,?,?,?,?,?,?,?,?,?,?)`, course.ID, run.Title, run.Semester, run.StudyProgram, run.CourseLevel, run.InstructorID, run.Status, run.StartDate, run.EndDate, run.Weeks, string(excluded), run.TestDateCount)
				if err == nil {
					SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
					http.Redirect(w, r, "/courses/"+course.Slug+"/instructor/courseruns/", http.StatusSeeOther)
					return
				}
				message = "Could not create course run."
			}
			renderCourseRunForm(w, tmpl, user, course, cu, courseRunFormData{Run: run, ExcludedWeeks: r.FormValue("excluded_weeks"), Instructors: loadInstructorOptions(db, course.ID, run.InstructorID), Error: message})
			return
		}
		renderCourseRunForm(w, tmpl, user, course, cu, courseRunFormData{Run: run, Instructors: loadInstructorOptions(db, course.ID, nil)})
	}
}

func EditCourseRun(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		course, cu := requireInstructor(w, r, db, r.PathValue("slug"))
		if course == nil {
			return
		}
		id, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		var run models.CourseRun
		err := scanCourseRun(db.QueryRow(`SELECT id,course_id,title,semester,study_program,course_level,instructor_id,status,start_date,end_date,weeks,excluded_weeks,test_date_count,enrollment_open FROM course_runs WHERE id=? AND course_id=?`, id, course.ID), &run)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		excludedParts := make([]string, len(run.ExcludedWeeks))
		for i, n := range run.ExcludedWeeks {
			excludedParts[i] = strconv.Itoa(n)
		}
		excludedText := strings.Join(excludedParts, ", ")
		if r.Method == http.MethodPost {
			message, ok := parseCourseRunForm(r, &run)
			if ok {
				excluded, _ := json.Marshal(run.ExcludedWeeks)
				_, err = db.Exec(`UPDATE course_runs SET title=?,semester=?,study_program=?,course_level=?,instructor_id=?,status=?,start_date=?,end_date=?,weeks=?,excluded_weeks=?,test_date_count=? WHERE id=? AND course_id=?`, run.Title, run.Semester, run.StudyProgram, run.CourseLevel, run.InstructorID, run.Status, run.StartDate, run.EndDate, run.Weeks, string(excluded), run.TestDateCount, id, course.ID)
				if err == nil {
					SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
					http.Redirect(w, r, "/courses/"+course.Slug+"/instructor/courseruns/", http.StatusSeeOther)
					return
				}
				message = "Could not update course run."
			}
			excludedText = r.FormValue("excluded_weeks")
			renderCourseRunForm(w, tmpl, user, course, cu, courseRunFormData{Run: run, ExcludedWeeks: excludedText, Instructors: loadInstructorOptions(db, course.ID, run.InstructorID), Error: message, IsEdit: true})
			return
		}
		renderCourseRunForm(w, tmpl, user, course, cu, courseRunFormData{Run: run, ExcludedWeeks: excludedText, Instructors: loadInstructorOptions(db, course.ID, run.InstructorID), IsEdit: true})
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
		err := scanCourseRun(db.QueryRow(`SELECT id,course_id,title,semester,study_program,course_level,instructor_id,status,start_date,end_date,weeks,excluded_weeks,test_date_count,enrollment_open FROM course_runs WHERE id=? AND course_id=?`, runID, course.ID), &run)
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
		err := scanCourseRun(db.QueryRow(`SELECT id,course_id,title,semester,study_program,course_level,instructor_id,status,start_date,end_date,weeks,excluded_weeks,test_date_count,enrollment_open FROM course_runs WHERE id=? AND course_id=?`, runID, course.ID), &run)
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
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/testdates/", http.StatusSeeOther)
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
			Reg    models.TestRegistration
			User   models.User
			Test   models.Test
			Result *models.TestResult
		}

		rows, err := db.Query(`
			SELECT tr.id, tr.user_id, tr.test_id, tr.test_date_id,
			       u.email, u.first_name, u.last_name,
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
				&row.User.Email, &row.User.FirstName, &row.User.LastName,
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
					percentage := resPercentage.Float64
					res.Percentage = &percentage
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

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		// Verify test date belongs to course
		var runCourseID, testDateRunID int64
		err := db.QueryRow(`SELECT cr.course_id, cr.id FROM test_dates td JOIN course_runs cr ON cr.id = td.course_run_id WHERE td.id = ?`, testDateID).Scan(&runCourseID, &testDateRunID)
		if err != nil || runCourseID != course.ID {
			http.NotFound(w, r)
			return
		}

		// Get all registration IDs for this test date. Parse and validate every
		// percentage before writing anything, so one bad value leaves all stored
		// results unchanged.
		rows, err := db.Query(`SELECT id FROM test_registrations WHERE test_date_id = ?`, testDateID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var regIDs []int64
		for rows.Next() {
			var id int64
			if err := rows.Scan(&id); err != nil {
				rows.Close()
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
			regIDs = append(regIDs, id)
		}
		rows.Close()

		type resultInput struct {
			registrationID int64
			attended       bool
			percentage     *float64
			passed         *bool
			notes          string
		}
		inputs := make([]resultInput, 0, len(regIDs))
		for _, regID := range regIDs {
			key := strconv.FormatInt(regID, 10)
			input := resultInput{
				registrationID: regID,
				attended:       r.FormValue("attended_"+key) == "1",
				notes:          r.FormValue("notes_" + key),
			}
			percentageStr := r.FormValue("percentage_" + key)
			if percentageStr != "" {
				percentage, parseErr := strconv.ParseFloat(percentageStr, 64)
				if parseErr != nil || math.IsNaN(percentage) || math.IsInf(percentage, 0) || percentage < 0 || percentage > 100 {
					SetFlash(w, FlashMessage{Type: "error", Message: "Percentage must be a number between 0 and 100. Results were not saved."})
					http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(testDateRunID, 10)+"/testdates/"+testDateIDStr+"/results/", http.StatusSeeOther)
					return
				}
				input.percentage = &percentage
			}
			passedStr := r.FormValue("passed_" + key)
			if passedStr == "1" {
				passed := true
				input.passed = &passed
			} else if passedStr == "0" {
				passed := false
				input.passed = &passed
			}
			inputs = append(inputs, input)
		}

		tx, err := db.Begin()
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		for _, input := range inputs {
			_, err = tx.Exec(`
				INSERT INTO test_results (test_registration_id, attended, percentage, passed, notes, recorded_by_id)
				VALUES (?, ?, ?, ?, ?, ?)
				ON CONFLICT(test_registration_id) DO UPDATE SET
					attended = excluded.attended,
					percentage = excluded.percentage,
					passed = excluded.passed,
					notes = excluded.notes,
					recorded_at = CURRENT_TIMESTAMP,
					recorded_by_id = excluded.recorded_by_id`,
				input.registrationID, boolToInt(input.attended), input.percentage, input.passed, input.notes, user.ID)
			if err != nil {
				tx.Rollback()
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
		}
		if err := tx.Commit(); err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Results saved."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(testDateRunID, 10)+"/testdates/"+testDateIDStr+"/results/", http.StatusSeeOther)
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
