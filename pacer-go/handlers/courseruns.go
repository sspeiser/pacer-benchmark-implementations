package handlers

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"net/http"
	"regexp"
	"strconv"
	"strings"

	"pacer/models"
)

var semesterPattern = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

var (
	studyProgramOptions = []string{"BIF", "BWI"}
	courseLevelOptions  = []string{"PRO-1", "PRO-2"}
)

// requireStaffOrInstructor allows any instructor of the course or any staff
// user. The assigned-instructor attribute does not yet scope access.
func requireStaffOrInstructor(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil
	}
	if !user.IsStaff && (cu == nil || !cu.IsInstructor) {
		http.Error(w, "forbidden", http.StatusForbidden)
		return nil, nil
	}
	return course, cu
}

// runStatusLabel maps the stored lowercase status to its badge text.
func runStatusLabel(status string) string {
	switch strings.ToLower(status) {
	case "active":
		return "Active"
	case "completed":
		return "Completed"
	case "demo":
		return "Demo"
	default:
		return status
	}
}

func runStatusClass(status string) string {
	switch strings.ToLower(status) {
	case "active":
		return "status-green"
	case "completed":
		return "status-completed"
	case "demo":
		return "status-pending"
	default:
		return "status-grey"
	}
}

// runListRow is one row of the course-run list.
type runListRow struct {
	models.CourseRun
	TestDates   int
	Enrolled    int
	StatusLabel string
	StatusClass string
}

// CourseRunList shows every run of the course in one table, with an optional
// status filter and a scope (my runs / all runs). Default is All + All runs.
func CourseRunList(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireStaffOrInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		statusFilter := r.URL.Query().Get("status")
		scope := r.URL.Query().Get("scope")
		if statusFilter == "" {
			statusFilter = "all"
		}
		if scope == "" {
			scope = "all"
		}

		where := "cr.course_id = ?"
		args := []any{course.ID}
		if statusFilter != "all" {
			where += " AND lower(cr.status) = ?"
			args = append(args, strings.ToLower(statusFilter))
		}
		if scope == "my" {
			where += " AND cr.instructor_id = ?"
			args = append(args, user.ID)
		}

		rows, err := db.Query(`
			SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date, cr.weeks,
			       cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
			       cr.semester, cr.study_program, cr.course_level, cr.instructor_id, cr.status,
			       u.username
			FROM course_runs cr
			LEFT JOIN users u ON u.id = cr.instructor_id
			WHERE `+where+`
			ORDER BY (cr.semester IS NULL) ASC, cr.semester DESC,
			         (cr.study_program IS NULL) ASC, cr.study_program ASC,
			         (cr.course_level IS NULL) ASC, cr.course_level ASC`, args...)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var runRows []runListRow
		for rows.Next() {
			var row runListRow
			var excludedJSON string
			var semester, program, level sql.NullString
			var instructorID sql.NullInt64
			var status, instructorName sql.NullString
			if err := rows.Scan(
				&row.ID, &row.CourseID, &row.Title, &row.StartDate, &row.EndDate,
				&row.Weeks, &excludedJSON, &row.TestDateCount, &row.EnrollmentOpen,
				&semester, &program, &level, &instructorID, &status, &instructorName,
			); err != nil {
				continue
			}
			json.Unmarshal([]byte(excludedJSON), &row.ExcludedWeeks)
			if semester.Valid && semester.String != "" {
				row.Semester = &semester.String
			}
			if program.Valid && program.String != "" {
				row.StudyProgram = &program.String
			}
			if level.Valid && level.String != "" {
				row.CourseLevel = &level.String
			}
			if instructorID.Valid {
				row.InstructorID = &instructorID.Int64
			}
			row.InstructorName = instructorName.String
			if status.Valid {
				row.Status = status.String
			}

			db.QueryRow(`SELECT COUNT(*) FROM test_dates WHERE course_run_id = ?`, row.ID).Scan(&row.TestDates)
			db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ?`, row.ID).Scan(&row.Enrolled)
			row.StatusLabel = runStatusLabel(row.Status)
			row.StatusClass = runStatusClass(row.Status)
			runRows = append(runRows, row)
		}

		tmpl.Render(w, "courses/manage_course_runs.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"CourseRuns":   runRows,
				"StatusFilter": statusFilter,
				"Scope":        scope,
			},
		})
	}
}

// instructorCandidate is one option of the run's instructor select.
type instructorCandidate struct {
	ID       int64
	Username string
}

// loadInstructorCandidates returns every staff user together with every
// instructor of the course. The run's currently assigned instructor, if any,
// is always among the options.
func loadInstructorCandidates(db *sql.DB, courseID, assignedUserID int64) []instructorCandidate {
	rows, err := db.Query(`
		SELECT u.id, u.username
		FROM users u
		WHERE u.is_active = 1 AND (u.is_staff = 1 OR u.id IN (
			SELECT cu.user_id FROM course_users cu
			WHERE cu.course_id = ? AND cu.is_instructor = 1
		))
		ORDER BY u.username`, courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	seen := make(map[int64]bool)
	var candidates []instructorCandidate
	for rows.Next() {
		var c instructorCandidate
		if err := rows.Scan(&c.ID, &c.Username); err != nil {
			continue
		}
		seen[c.ID] = true
		candidates = append(candidates, c)
	}

	if assignedUserID > 0 && !seen[assignedUserID] {
		var username string
		if err := db.QueryRow(`SELECT username FROM users WHERE id = ?`, assignedUserID).Scan(&username); err == nil {
			candidates = append(candidates, instructorCandidate{ID: assignedUserID, Username: username})
		}
	}
	return candidates
}

// runFormValues holds the plain form values of the create/edit form.
type runFormValues struct {
	Title         string
	Semester      string
	StudyProgram  string
	CourseLevel   string
	InstructorID  int64
	Status        string
	StartDate     string
	EndDate       string
	Weeks         int
	ExcludedWeeks string
	TestDateCount int
}

func parseInt64Value(s string) int64 {
	v, err := strconv.ParseInt(strings.TrimSpace(s), 10, 64)
	if err != nil || v < 0 {
		return 0
	}
	return v
}

func parseIntDefault(s string, fallback int) int {
	v, err := strconv.Atoi(strings.TrimSpace(s))
	if err != nil || v < 0 {
		return fallback
	}
	return v
}

func parseRunForm(r *http.Request) runFormValues {
	f := runFormValues{
		Title:         strings.TrimSpace(r.FormValue("title")),
		Semester:      strings.TrimSpace(r.FormValue("semester")),
		StudyProgram:  strings.TrimSpace(r.FormValue("study_program")),
		CourseLevel:   strings.TrimSpace(r.FormValue("course_level")),
		InstructorID:  parseInt64Value(r.FormValue("instructor")),
		Status:        strings.ToLower(strings.TrimSpace(r.FormValue("status"))),
		StartDate:     strings.TrimSpace(r.FormValue("start_date")),
		EndDate:       strings.TrimSpace(r.FormValue("end_date")),
		Weeks:         parseIntDefault(r.FormValue("weeks"), 12),
		ExcludedWeeks: strings.TrimSpace(r.FormValue("excluded_weeks")),
		TestDateCount: parseIntDefault(r.FormValue("test_date_count"), 6),
	}
	if f.Status == "" {
		f.Status = "active"
	}
	return f
}

func validateRunForm(f runFormValues) []string {
	var errs []string
	if f.Title == "" {
		errs = append(errs, "Title is required.")
	}
	if f.Status != "active" && f.Status != "completed" && f.Status != "demo" {
		errs = append(errs, "Status must be one of Active, Completed or Demo.")
	}
	// A Demo run is exempt from the semester format rule and may omit it.
	if f.Status != "demo" && !semesterPattern.MatchString(f.Semester) {
		errs = append(errs, "Semester must look like 2026-WS or 2026-SS.")
	}
	if !containsString(studyProgramOptions, f.StudyProgram) {
		errs = append(errs, "Study program must be one of BIF, BWI.")
	}
	if !containsString(courseLevelOptions, f.CourseLevel) {
		errs = append(errs, "Course level must be one of PRO-1, PRO-2.")
	}
	if f.StartDate == "" {
		errs = append(errs, "Start date is required.")
	}
	if f.EndDate == "" {
		errs = append(errs, "End date is required.")
	}
	if f.Weeks < 1 {
		errs = append(errs, "Weeks must be at least 1.")
	}
	if f.TestDateCount < 0 {
		errs = append(errs, "Test date count must be at least 0.")
	}
	if f.ExcludedWeeks != "" && !excludedWeeksPattern.MatchString(f.ExcludedWeeks) {
		errs = append(errs, "Excluded weeks must be a comma-separated list of week numbers.")
	}
	return errs
}

var excludedWeeksPattern = regexp.MustCompile(`^[\s,]*(\d+[\s,]*)*$`)

func containsString(values []string, v string) bool {
	for _, s := range values {
		if s == v {
			return true
		}
	}
	return false
}

// excludedWeeksJSON serializes the comma-separated form value to the JSON
// array stored in the database.
func excludedWeeksJSON(raw string) (string, error) {
	weeks := []int{}
	for _, part := range strings.Split(raw, ",") {
		part = strings.TrimSpace(part)
		if part == "" {
			continue
		}
		n, err := strconv.Atoi(part)
		if err != nil || n < 1 {
			return "", fmt.Errorf("invalid week number %q", part)
		}
		weeks = append(weeks, n)
	}
	data, err := json.Marshal(weeks)
	if err != nil {
		return "", err
	}
	return string(data), nil
}

// formValueMap converts the form values (or the run's stored values) into the
// string map consumed by the form template.
func formValueMap(f runFormValues) map[string]string {
	return map[string]string{
		"Title":         f.Title,
		"Semester":      f.Semester,
		"StudyProgram":  f.StudyProgram,
		"CourseLevel":   f.CourseLevel,
		"InstructorID":  strconv.FormatInt(f.InstructorID, 10),
		"Status":        f.Status,
		"StartDate":     f.StartDate,
		"EndDate":       f.EndDate,
		"Weeks":         strconv.Itoa(f.Weeks),
		"ExcludedWeeks": f.ExcludedWeeks,
		"TestDateCount": strconv.Itoa(f.TestDateCount),
	}
}

func formValuesFromRun(run *models.CourseRun) runFormValues {
	weeks := []string{}
	for _, w := range run.ExcludedWeeks {
		weeks = append(weeks, strconv.Itoa(w))
	}
	f := runFormValues{
		Title:         run.Title,
		Semester:      derefString(run.Semester),
		StudyProgram:  derefString(run.StudyProgram),
		CourseLevel:   derefString(run.CourseLevel),
		InstructorID:  derefIntPtr(run.InstructorID),
		Status:        strings.ToLower(run.Status),
		StartDate:     run.StartDate,
		EndDate:       run.EndDate,
		Weeks:         run.Weeks,
		ExcludedWeeks: strings.Join(weeks, ", "),
		TestDateCount: run.TestDateCount,
	}
	if f.Status == "" {
		f.Status = "active"
	}
	if f.StudyProgram == "" {
		f.StudyProgram = studyProgramOptions[0]
	}
	if f.CourseLevel == "" {
		f.CourseLevel = courseLevelOptions[0]
	}
	return f
}

func derefString(p *string) string {
	if p == nil {
		return ""
	}
	return *p
}

func derefIntPtr(p *int64) int64 {
	if p == nil {
		return 0
	}
	return *p
}

func renderRunForm(w http.ResponseWriter, r *http.Request, tmpl TemplateRenderer,
	course *models.Course, cu *models.CourseUser, flash []FlashMessage,
	heading, action string, f runFormValues, candidates []instructorCandidate, errs []string) {
	user := MustGetUser(r)
	tmpl.Render(w, "courses/course_run_form.html", PageData{
		User:       user,
		Course:     course,
		CourseUser: cu,
		Flash:      flash,
		ActiveTab:  "instructor",
		Data: map[string]any{
			"Heading":       heading,
			"Action":        action,
			"Form":          formValueMap(f),
			"Errors":        errs,
			"Instructors":   candidates,
			"StudyPrograms": studyProgramOptions,
			"CourseLevels":  courseLevelOptions,
		},
	})
}

// saveCourseRun inserts (runID == 0) or updates a run from form values.
func saveCourseRun(db *sql.DB, courseID, runID int64, f runFormValues) (int64, error) {
	excludedJSON, err := excludedWeeksJSON(f.ExcludedWeeks)
	if err != nil {
		return 0, err
	}
	var semester, program, level any
	semester, program, level = nullIfEmpty(f.Semester), nullIfEmpty(f.StudyProgram), nullIfEmpty(f.CourseLevel)
	var instructorID any
	if f.InstructorID > 0 {
		instructorID = f.InstructorID
	}

	if runID == 0 {
		res, err := db.Exec(`
			INSERT INTO course_runs
				(course_id, title, start_date, end_date, weeks, excluded_weeks, test_date_count,
				 semester, study_program, course_level, instructor_id, status)
			VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
			courseID, f.Title, f.StartDate, f.EndDate, f.Weeks, excludedJSON, f.TestDateCount,
			semester, program, level, instructorID, f.Status,
		)
		if err != nil {
			return 0, err
		}
		return res.LastInsertId()
	}

	res, err := db.Exec(`
		UPDATE course_runs SET
			title = ?, start_date = ?, end_date = ?, weeks = ?, excluded_weeks = ?, test_date_count = ?,
			semester = ?, study_program = ?, course_level = ?, instructor_id = ?, status = ?
		WHERE id = ? AND course_id = ?`,
		f.Title, f.StartDate, f.EndDate, f.Weeks, excludedJSON, f.TestDateCount,
		semester, program, level, instructorID, f.Status,
		runID, courseID,
	)
	if err != nil {
		return 0, err
	}
	n, err := res.RowsAffected()
	if err != nil || n == 0 {
		return 0, sql.ErrNoRows
	}
	return runID, nil
}

func nullIfEmpty(s string) any {
	if s == "" {
		return nil
	}
	return s
}

func courseRunListURL(slug string) string {
	return "/courses/" + slug + "/instructor/courseruns"
}

// loadCourseRun loads a run that belongs to the course, or (nil, false).
func loadCourseRun(db *sql.DB, courseID, runID int64) (*models.CourseRun, bool) {
	var run models.CourseRun
	var semester, program, level sql.NullString
	var instructorID sql.NullInt64
	var status sql.NullString
	var excludedJSON string
	err := db.QueryRow(`
		SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks, test_date_count,
		       enrollment_open, semester, study_program, course_level, instructor_id, status
		FROM course_runs WHERE id = ? AND course_id = ?`, runID, courseID).Scan(
		&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.EndDate,
		&run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
		&semester, &program, &level, &instructorID, &status,
	)
	if err != nil {
		return nil, false
	}
	json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
	if semester.Valid && semester.String != "" {
		run.Semester = &semester.String
	}
	if program.Valid && program.String != "" {
		run.StudyProgram = &program.String
	}
	if level.Valid && level.String != "" {
		run.CourseLevel = &level.String
	}
	if instructorID.Valid {
		run.InstructorID = &instructorID.Int64
	}
	if status.Valid {
		run.Status = status.String
	}
	return &run, true
}

// CourseRunCreateGet shows the create form.
func CourseRunCreateGet(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireStaffOrInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		f := runFormValues{
			Status:        "active",
			Weeks:         12,
			TestDateCount: 6,
			StudyProgram:  studyProgramOptions[0],
			CourseLevel:   courseLevelOptions[0],
		}
		renderRunForm(w, r, tmpl, course, cu, flash,
			"Create course run",
			"/courses/"+slug+"/instructor/courseruns/new/",
			f, loadInstructorCandidates(db, course.ID, 0), nil,
		)
	}
}

// CourseRunCreatePost creates a run from the form.
func CourseRunCreatePost(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		course, cu := requireStaffOrInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		f := parseRunForm(r)
		errs := validateRunForm(f)
		if len(errs) > 0 {
			renderRunForm(w, r, tmpl, course, cu, nil,
				"Create course run",
				"/courses/"+slug+"/instructor/courseruns/new/",
				f, loadInstructorCandidates(db, course.ID, f.InstructorID), errs,
			)
			return
		}

		if _, err := saveCourseRun(db, course.ID, 0, f); err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
		http.Redirect(w, r, courseRunListURL(slug), http.StatusFound)
	}
}

// CourseRunEditGet shows the edit form.
func CourseRunEditGet(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		flash := ConsumeFlash(w, r)

		course, cu := requireStaffOrInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, ok := loadCourseRun(db, course.ID, runID)
		if !ok {
			http.NotFound(w, r)
			return
		}

		renderRunForm(w, r, tmpl, course, cu, flash,
			"Edit course run",
			"/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/edit/",
			formValuesFromRun(run), loadInstructorCandidates(db, course.ID, derefIntPtr(run.InstructorID)), nil,
		)
	}
}

// CourseRunEditPost updates a run from the form.
func CourseRunEditPost(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		course, cu := requireStaffOrInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, ok := loadCourseRun(db, course.ID, runID)
		if !ok {
			http.NotFound(w, r)
			return
		}

		f := parseRunForm(r)
		// On edit, fields left out of the submission keep the run's existing
		// values; only fields that are present are replaced and validated.
		if strings.TrimSpace(r.FormValue("title")) == "" {
			f.Title = run.Title
		}
		if strings.TrimSpace(r.FormValue("start_date")) == "" {
			f.StartDate = run.StartDate
		}
		if strings.TrimSpace(r.FormValue("end_date")) == "" {
			f.EndDate = run.EndDate
		}
		if strings.TrimSpace(r.FormValue("weeks")) == "" {
			f.Weeks = run.Weeks
		}
		if strings.TrimSpace(r.FormValue("test_date_count")) == "" {
			f.TestDateCount = run.TestDateCount
		}
		if strings.TrimSpace(r.FormValue("excluded_weeks")) == "" {
			weeks := []string{}
			for _, w := range run.ExcludedWeeks {
				weeks = append(weeks, strconv.Itoa(w))
			}
			f.ExcludedWeeks = strings.Join(weeks, ", ")
		}
		if strings.TrimSpace(r.FormValue("semester")) == "" {
			f.Semester = derefString(run.Semester)
		}
		if strings.TrimSpace(r.FormValue("study_program")) == "" {
			f.StudyProgram = derefString(run.StudyProgram)
		}
		if strings.TrimSpace(r.FormValue("course_level")) == "" {
			f.CourseLevel = derefString(run.CourseLevel)
		}
		if r.FormValue("instructor") == "" {
			f.InstructorID = derefIntPtr(run.InstructorID)
		}
		errs := validateRunForm(f)
		if len(errs) > 0 {
			renderRunForm(w, r, tmpl, course, cu, nil,
				"Edit course run",
				"/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/edit/",
				f, loadInstructorCandidates(db, course.ID, f.InstructorID), errs,
			)
			return
		}

		if _, err := saveCourseRun(db, course.ID, run.ID, f); err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
		http.Redirect(w, r, courseRunListURL(slug), http.StatusFound)
	}
}

// runTestDateItem is one row of a run's test-dates page.
type runTestDateItem struct {
	models.TestDate
	RegistrationCount int
}

// CourseRunTestDates shows the run's test dates with the record-results,
// export-CSV and create-test-dates actions.
func CourseRunTestDates(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		flash := ConsumeFlash(w, r)

		course, cu := requireStaffOrInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, ok := loadCourseRun(db, course.ID, runID)
		if !ok {
			http.NotFound(w, r)
			return
		}

		tdRows, err := db.Query(`
			SELECT id, course_run_id, scheduled_at, registration_deadline
			FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer tdRows.Close()

		var testDates []runTestDateItem
		for tdRows.Next() {
			var td runTestDateItem
			if err := tdRows.Scan(&td.ID, &td.CourseRunID, &td.ScheduledAt, &td.RegistrationDeadline); err != nil {
				continue
			}
			db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ?`, td.ID).Scan(&td.RegistrationCount)
			testDates = append(testDates, td)
		}

		user := MustGetUser(r)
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
