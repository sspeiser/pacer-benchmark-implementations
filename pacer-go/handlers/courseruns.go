package handlers

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"net/http"
	"regexp"
	"strconv"
	"time"

	"pacer/models"
)

var semesterRegex = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

// ManageCourseRuns shows the course runs list with sorting/filtering.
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
		scopeFilter := r.URL.Query().Get("scope")

		rows, err := queryCourseRuns(db, course.ID, statusFilter, scopeFilter, strconv.FormatInt(cu.UserID, 10))
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type TestDateItem struct {
			TestDate          models.TestDate
			RegistrationCount int
		}
		type RunItem struct {
			Run              models.CourseRun
			InstructorName   string
			EnrollmentCount  int
			TestDateCount    int
			TestDates        []TestDateItem
		}
		var runItems []RunItem
		for rows.Next() {
			var item RunItem
			var excludedJSON, semesterVal, studyProgVal, courseLevelVal string
			var instrID sql.NullInt64

			if err := rows.Scan(
				&item.Run.ID, &item.Run.CourseID, &item.Run.Title,
				&item.Run.StartDate, &item.Run.EndDate,
				&item.Run.Weeks, &excludedJSON, &item.Run.TestDateCount, &item.Run.EnrollmentOpen,
				&semesterVal, &studyProgVal, &courseLevelVal,
				&instrID, &item.Run.Status,
				&item.TestDateCount, &item.EnrollmentCount,
			); err != nil {
				continue
			}
			json.Unmarshal([]byte(excludedJSON), &item.Run.ExcludedWeeks)

			if semesterVal != "" {
				item.Run.Semester = &semesterVal
			}
			if studyProgVal != "" {
				item.Run.StudyProgram = &studyProgVal
			}
			if courseLevelVal != "" {
				item.Run.CourseLevel = &courseLevelVal
			}
			if instrID.Valid && instrID.Int64 > 0 {
				item.Run.InstructorID = &instrID.Int64

				var userName string
				db.QueryRow(`SELECT username FROM users WHERE id = ?`, instrID.Int64).Scan(&userName)
				item.InstructorName = userName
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
				"ScopeFilter":  scopeFilter,
			},
		})
	}
}

// queryCourseRuns executes the course runs query with optional filters and proper sorting.
func queryCourseRuns(db *sql.DB, courseID int64, statusFilter, scopeFilter, instructorIDStr string) (*sql.Rows, error) {
	query := `SELECT cr.id, cr.course_id, cr.title,
		       cr.start_date, cr.end_date,
		       cr.weeks, cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
		       cr.semester, cr.study_program, cr.course_level,
		       cr.instructor_id, cr.status,
		       (SELECT COUNT(*) FROM test_dates WHERE course_run_id = cr.id) AS td_count,
		       (SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = cr.id) AS enrolled
		FROM course_runs cr
		WHERE cr.course_id = ?`

	args := []any{courseID}

	if statusFilter != "" {
		query += " AND LOWER(cr.status) = LOWER(?)"
		args = append(args, statusFilter)
	}

	if scopeFilter == "my" && instructorIDStr != "" {
		instrID, err := strconv.ParseInt(instructorIDStr, 10, 64)
		if err == nil && instrID > 0 {
			query += " AND cr.instructor_id = ?"
			args = append(args, instrID)
		}
	}

	query += ` ORDER BY
		CASE WHEN cr.semester IS NULL OR cr.semester = '' THEN 1 ELSE 0 END,
		cr.semester DESC,
		CASE WHEN cr.study_program IS NULL OR cr.study_program = '' THEN 1 ELSE 0 END,
		cr.study_program ASC,
		CASE WHEN cr.course_level IS NULL OR cr.course_level = '' THEN 1 ELSE 0 END,
		cr.course_level ASC`

	return db.Query(query, args...)
}

// NewCourseRun shows the form for creating a new course run.
func NewCourseRun(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		instructors, err := buildRunInstructorOptions(db, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		tmpl.Render(w, "courses/new_course_run.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Instructors": instructors,
			},
		})
	}
}

// CreateCourseRun handles POST to create a new course run.
func CreateCourseRun(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		_ = cu
		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		title := r.FormValue("title")
		semester := r.FormValue("semester")
		studyProgram := r.FormValue("study_program")
		courseLevel := r.FormValue("course_level")
		instructorStr := r.FormValue("instructor")
		status := r.FormValue("status")
		startDate := r.FormValue("start_date")
		endDate := r.FormValue("end_date")
		weeksStr := r.FormValue("weeks")
		exclWeeksStr := r.FormValue("excluded_weeks")

		if title == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "Title is required."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/new", slug), http.StatusFound)
			return
		}

		if status != "demo" && semester != "" {
			if !semesterRegex.MatchString(semester) {
				SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
				http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/new", slug), http.StatusFound)
				return
			}
		}

		if status == "" {
			status = "active"
		}

		validPrograms := map[string]bool{"BIF": true, "BWI": true}
		if studyProgram != "" && !validPrograms[studyProgram] {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid study program."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/new", slug), http.StatusFound)
			return
		}

		validLevels := map[string]bool{"PRO-1": true, "PRO-2": true}
		if courseLevel != "" && !validLevels[courseLevel] {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid course level."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/new/", slug), http.StatusFound)
			return
		}

		if startDate == "" || endDate == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "Start and end dates are required."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/new/", slug), http.StatusFound)
			return
		}

		weeks := 12
		if weeksStr != "" {
			w, err := strconv.Atoi(weeksStr)
			if err == nil && w > 0 {
				weeks = w
			}
		}

		var instrID sql.NullInt64
		if instructorStr != "" {
			val, _ := strconv.ParseInt(instructorStr, 10, 64)
			if val > 0 {
				instrID = sql.NullInt64{Valid: true, Int64: val}
			}
		}

		exclWeeksJSON := `[]`
		if exclWeeksStr != "" {
			exclWeeksJSON = "\"" + exclWeeksStr + "\""
		}

		var result struct {
			runID int64
		}
		err := db.QueryRow(`
			SELECT id FROM course_runs WHERE id = (
				INSERT INTO course_runs (course_id, title, semester, study_program, course_level, instructor_id, status, start_date, end_date, weeks, test_date_count, enrollment_open, excluded_weeks)
				VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 6, 1, ?)
				RETURNING id
			)`, course.ID, title,
			nilValue(semester), nilValue(studyProgram), nilValue(courseLevel),
			instrID, status, startDate, endDate, weeks, exclWeeksJSON).Scan(&result.runID)

		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("Could not create course run: %v", err)})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/new/", slug), http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
		http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/", slug), http.StatusFound)
	}
}

// EditCourseRun shows the edit form for an existing course run.
func EditCourseRun(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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
		var semesterVal, studyProgVal, courseLevelVal string
		var instrID sql.NullInt64

		err := db.QueryRow(`SELECT id, title, start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open,
				       semester, study_program, course_level, instructor_id, status
			FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(
				&run.ID, &run.Title, &run.StartDate, &run.EndDate, &run.Weeks, nil, &run.TestDateCount, &run.EnrollmentOpen,
				&semesterVal, &studyProgVal, &courseLevelVal,
				&instrID, &run.Status)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		run.Semester = ptrString(semesterVal)
		run.StudyProgram = ptrString(studyProgVal)
		run.CourseLevel = ptrString(courseLevelVal)
		if instrID.Valid && instrID.Int64 > 0 {
			run.InstructorID = &instrID.Int64
		}

		instructors, err := buildRunInstructorOptions(db, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		// Extract instructor ID for template comparison (pointer to int)
		selectedInstrID := int64(0)
		if run.InstructorID != nil {
			selectedInstrID = *run.InstructorID
		}

		tmpl.Render(w, "courses/edit_course_run.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":              run,
				"Instructors":       instructors,
				"SelectedInstrID":  selectedInstrID,
			},
		})
	}
}

// UpdateCourseRun handles POST for editing a course run.
func UpdateCourseRun(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		_ = cu
		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		title := r.FormValue("title")
		semester := r.FormValue("semester")
		studyProgram := r.FormValue("study_program")
		courseLevel := r.FormValue("course_level")
		instructorStr := r.FormValue("instructor")
		status := r.FormValue("status")
		startDate := r.FormValue("start_date")
		endDate := r.FormValue("end_date")
		weeksStr := r.FormValue("weeks")
		exclWeeksStr := r.FormValue("excluded_weeks")

		if title == "" || startDate == "" || endDate == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "Title and dates are required."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%s/edit/", slug, runIDStr), http.StatusFound)
			return
		}

		if status != "demo" && semester != "" {
			if !semesterRegex.MatchString(semester) {
				SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
				http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%s/edit/", slug, runIDStr), http.StatusFound)
				return
			}
		}

		statusFromDB := ""
		db.QueryRow(`SELECT status FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(&statusFromDB)
		if status == "" {
			status = statusFromDB
		}

		exclWeeksJSON := `[]`
		if exclWeeksStr != "" {
			exclWeeksJSON = "\"" + exclWeeksStr + "\""
		}

		var instructorID sql.NullInt64
		if instructorStr != "" {
			val, _ := strconv.ParseInt(instructorStr, 10, 64)
			instructorID = sql.NullInt64{Valid: val > 0, Int64: val}
		} else {
			instructorID = sql.NullInt64{}
		}

		var weeksVal int
		if weeksStr != "" {
			wi, _ := strconv.Atoi(weeksStr)
			weeksVal = wi
		} else {
			db.QueryRow(`SELECT weeks FROM course_runs WHERE id = ?`, runID).Scan(&weeksVal)
			if weeksVal == 0 {
				weeksVal = 12
			}
		}

		tx, err := db.Begin()
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer tx.Rollback()

		oldEnd := ""
		db.QueryRow(`SELECT end_date FROM course_runs WHERE id = ?`, runID).Scan(&oldEnd)

		_, err = tx.Exec(`UPDATE course_runs SET title = ?, semester = ?, study_program = ?, course_level = ?,
			instructor_id = ?, status = ?, start_date = ?, end_date = ?, weeks = ?, excluded_weeks = ?
			WHERE id = ? AND course_id = ?`,
			title, nilValue(semester), nilValue(studyProgram), nilValue(courseLevel),
			instructorID, status, startDate, endDate, weeksVal, exclWeeksJSON, runID, course.ID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("Error updating run: %v", err)})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%s/edit/", slug, runIDStr), http.StatusFound)
			return
		}

		now := time.Now().UTC().Format("2006-01-02")
		if endDate < now && status == "active" {
			tx.Exec(`UPDATE course_runs SET status = 'completed' WHERE id = ?`, runID)
		} else if endDate >= now && status == "completed" {
			tx.Exec(`UPDATE course_runs SET status = 'active' WHERE id = ?`, runID)
		}

		if err := tx.Commit(); err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
		http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/", slug), http.StatusFound)
	}
}

// CurrentRunDetail shows the detail page for a specific course run.
func CurrentRunDetail(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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

		type TestDateItem struct {
			TestDate          models.TestDate
			RegistrationCount int
		}
		type Enrollment struct {
			UserID       int64
			Email        string
			FirstName    string
			LastName     string
			EnrolledAt   string
			CompletedTests int
		}

		var run models.CourseRun
		var semesterVal, studyProgVal, courseLevelVal string
		var instrID sql.NullInt64

		err := db.QueryRow(`SELECT cr.id, cr.title, cr.start_date, cr.end_date, cr.weeks, cr.excluded_weeks,
				       cr.test_date_count, cr.enrollment_open, cr.semester, cr.study_program,
				       cr.course_level, cr.instructor_id, cr.status
			FROM course_runs cr WHERE cr.id = ? AND cr.course_id = ?`, runID, course.ID).Scan(
				&run.ID, &run.Title, &run.StartDate, &run.EndDate, &run.Weeks, nil, &run.TestDateCount,
				&run.EnrollmentOpen, &semesterVal, &studyProgVal, &courseLevelVal,
				&instrID, &run.Status)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		run.Semester = ptrString(semesterVal)
		run.StudyProgram = ptrString(studyProgVal)
		run.CourseLevel = ptrString(courseLevelVal)
		if instrID.Valid && instrID.Int64 > 0 {
			run.InstructorID = &instrID.Int64
		}

		var instructorName string
		if run.InstructorID != nil && *run.InstructorID > 0 {
			db.QueryRow(`SELECT first_name || ' ' || last_name FROM users WHERE id = ?`, *run.InstructorID).Scan(&instructorName)
		}

		var testDates []TestDateItem
		tdRows, _ := db.Query(`SELECT td.id, td.course_run_id, td.scheduled_at, td.registration_deadline FROM test_dates td WHERE td.course_run_id = ? ORDER BY td.scheduled_at`, runID)
		if tdRows != nil {
			for tdRows.Next() {
				var item TestDateItem
				tdRows.Scan(&item.TestDate.ID, &item.TestDate.CourseRunID, &item.TestDate.ScheduledAt, &item.TestDate.RegistrationDeadline)
				db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ?`, item.TestDate.ID).Scan(&item.RegistrationCount)
				testDates = append(testDates, item)
			}
			tdRows.Close()
		}

		var enrollments []Enrollment
		enrRows, _ := db.Query(`SELECT crp.user_id, u.email, u.first_name, u.last_name, crp.enrolled_at
			FROM course_run_enrollments crp JOIN users u ON u.id = crp.user_id
			WHERE crp.course_run_id = ?`, runID)
		if enrRows != nil {
			for enrRows.Next() {
				var e Enrollment
				enrRows.Scan(&e.UserID, &e.Email, &e.FirstName, &e.LastName, &e.EnrolledAt)
				enrollments = append(enrollments, e)
			}
			enrRows.Close()
		}

		var enrollmentCount int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ?`, runID).Scan(&enrollmentCount)

		tmpl.Render(w, "courses/course_run_detail.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":           run,
				"InstructorName": instructorName,
				"TestDates":     testDates,
				"Enrollments":   enrollments,
				"EnrollmentCount": enrollmentCount,
			},
		})
	}
}

// nilValue returns a string value or sql.NullString{} if empty.
func nilValue(s string) sql.NullString {
	if s == "" {
		return sql.NullString{Valid: false}
	}
	return sql.NullString{Valid: true, String: s}
}

// ptrString returns a pointer to the string or nil if empty.
func ptrString(s string) *string {
	if s == "" {
		return nil
	}
	return &s
}

// InstructorOption represents an HTML select option for run instructor assignment.
type InstructorOption struct {
	Value       int64  `json:"value"`
	DisplayName string `json:"display_name"`
}

// buildRunInstructorOptions returns the list of instructors for a course as options.
func buildRunInstructorOptions(db *sql.DB, courseID int64) ([]InstructorOption, error) {
	rows, err := db.Query(`SELECT u.id, u.first_name || ' ' || u.last_name as name
		FROM users u JOIN course_users cu ON cu.user_id = u.id
		WHERE cu.course_id = ? AND cu.is_instructor = 1
		ORDER BY u.last_name`, courseID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var opts []InstructorOption
	for rows.Next() {
		var opt InstructorOption
		rows.Scan(&opt.Value, &opt.DisplayName)
		opts = append(opts, opt)
	}
	return opts, rows.Err()
}
