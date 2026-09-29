package handlers

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"

	"pacer/models"
)

// semesterPattern is the required semester format for non-Demo runs:
// a four-digit year, a hyphen, then uppercase SS (summer) or WS (winter).
var semesterPattern = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

// allowedStudyPrograms and allowedCourseLevels are the value sets selectable
// on the create/edit form. They are fixed for now; a later change may extend
// them or add an interface for managing them.
var (
	allowedStudyPrograms = []string{"BIF", "BWI"}
	allowedCourseLevels  = []string{"PRO-1", "PRO-2"}
)

// runFormValues carries the parsed create/edit form values.
type runFormValues struct {
	Title         string
	Semester      string
	StudyProgram  string
	CourseLevel   string
	InstructorID  *int64
	Status        string
	StartDate     string
	EndDate       string
	Weeks         int
	ExcludedWeeks []string
	TestDateCount int
}

// requireRunAccess loads the course for the slug and verifies that the
// current user is an instructor of the course or a staff user. Course runs
// carry no fine-grained access control yet: any course instructor (or staff
// user) may manage any run of the course.
func requireRunAccess(w http.ResponseWriter, r *http.Request, database *sql.DB, slug string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(database, slug, user.ID)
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

// instructorCandidates returns every active staff user together with every
// active instructor of the course, deduplicated and sorted by username.
// The run's currently assigned instructor (if any) is always included.
func instructorCandidates(database *sql.DB, course *models.Course, currentInstructorID *int64) []models.User {
	rows, err := database.Query(`
		SELECT u.id, u.username
		FROM users u
		WHERE u.is_active = 1
		  AND (u.is_staff = 1
		       OR u.id IN (SELECT cu.user_id FROM course_users cu
		                   WHERE cu.course_id = ? AND cu.is_instructor = 1))
		ORDER BY u.username`, course.ID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var candidates []models.User
	seen := make(map[int64]bool)
	for rows.Next() {
		var u models.User
		if err := rows.Scan(&u.ID, &u.Username); err != nil {
			continue
		}
		if !seen[u.ID] {
			seen[u.ID] = true
			candidates = append(candidates, u)
		}
	}

	if currentInstructorID != nil && !seen[*currentInstructorID] {
		var u models.User
		if err := database.QueryRow(`SELECT id, username FROM users WHERE id = ?`, *currentInstructorID).Scan(&u.ID, &u.Username); err == nil {
			candidates = append([]models.User{u}, candidates...)
		}
	}
	return candidates
}

// mustJSON marshals a value to a JSON string (panics on error, which cannot
// happen for the simple types used here).
func mustJSON(v any) []byte {
	data, err := json.Marshal(v)
	if err != nil {
		panic(err)
	}
	return data
}

// parseFormDate returns the value of a date form field, or an error if missing
// or not a valid YYYY-MM-DD date.
func parseFormDate(r *http.Request, name string) (string, error) {
	s := strings.TrimSpace(r.FormValue(name))
	if s == "" {
		return "", fmt.Errorf("%s is required", name)
	}
	if _, err := time.Parse("2006-01-02", s); err != nil {
		return "", err
	}
	return s, nil
}

// runListURL returns the canonical course-run list URL for the course.
func runListURL(slug string) string {
	return "/courses/" + slug + "/instructor/courseruns"
}

// CourseRunRow is one row of the course-run list.
type CourseRunRow struct {
	models.CourseRun
	InstructorName string
	TestDateNumber int
	EnrolledNumber int
}

// CourseRunList shows all course runs of the course in one table.
func CourseRunList(database *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireRunAccess(w, r, database, slug)
		if course == nil {
			return
		}

		query := r.URL.Query()
		statusFilter := strings.TrimSpace(query.Get("status"))
		scope := strings.ToLower(strings.TrimSpace(query.Get("scope")))

		where := []string{"cr.course_id = ?"}
		args := []any{course.ID}
		if statusFilter != "" && strings.ToLower(statusFilter) != "all" {
			where = append(where, "cr.status = ?")
			args = append(args, strings.ToLower(statusFilter))
		}
		if scope == "my" || scope == "my runs" {
			where = append(where, "cr.instructor_id = ?")
			args = append(args, user.ID)
		}

		listSQL := `
			SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date,
			       cr.weeks, cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
			       COALESCE(cr.semester, ''),
			       COALESCE(cr.study_program, ''),
			       COALESCE(cr.course_level, ''),
			       cr.instructor_id,
			       COALESCE(cr.status, ''),
			       COALESCE(ins.username, ''),
			       (SELECT COUNT(*) FROM test_dates td WHERE td.course_run_id = cr.id),
			       (SELECT COUNT(*) FROM course_run_enrollments cre WHERE cre.course_run_id = cr.id)
			FROM course_runs cr
			LEFT JOIN users ins ON ins.id = cr.instructor_id
			WHERE ` + strings.Join(where, " AND ") + `
			ORDER BY
				CASE WHEN COALESCE(cr.semester, '') = '' THEN 1 ELSE 0 END,
				COALESCE(cr.semester, '') DESC,
				COALESCE(cr.study_program, '') ASC,
				COALESCE(cr.course_level, '') ASC`
		rows, err := database.Query(listSQL, args...)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var courseRunRows []CourseRunRow
		for rows.Next() {
			row := CourseRunRow{}
			var excludedJSON string
			var instructorID sql.NullInt64
			if err := rows.Scan(
				&row.ID, &row.CourseID, &row.Title, &row.StartDate, &row.EndDate,
				&row.Weeks, &excludedJSON, &row.TestDateCount, &row.EnrollmentOpen,
				&row.Semester, &row.StudyProgram, &row.CourseLevel,
				&instructorID, &row.Status,
				&row.InstructorName,
				&row.TestDateNumber, &row.EnrolledNumber,
			); err != nil {
				continue
			}
			json.Unmarshal([]byte(excludedJSON), &row.ExcludedWeeks)
			if instructorID.Valid {
				id := instructorID.Int64
				row.InstructorID = &id
			}
			courseRunRows = append(courseRunRows, row)
		}
		if courseRunRows == nil {
			courseRunRows = []CourseRunRow{}
		}

		displayStatusFilter := strings.TrimSpace(query.Get("status"))
		if displayStatusFilter == "" {
			displayStatusFilter = "All"
		}
		scopeText := query.Get("scope")
		if scopeText == "" {
			scopeText = "All runs"
		}

		tmpl.Render(w, "courses/course_runs_list.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Runs":         courseRunRows,
				"StatusFilter": displayStatusFilter,
				"Scope":        scopeText,
			},
		})
	}
}

// runFormErrors validates the form values, applying the semester format rule
// except when the run's status is Demo. Returns the sanitized values and any
// error messages.
func parseRunForm(r *http.Request, database *sql.DB) (runFormValues, []string) {
	var errors []string
	v := runFormValues{Weeks: 12, TestDateCount: 6, Status: "active"}

	v.Title = strings.TrimSpace(r.FormValue("title"))
	if v.Title == "" {
		errors = append(errors, "Title is required.")
	}

	status := strings.ToLower(strings.TrimSpace(r.FormValue("status")))
	switch status {
	case "active", "completed", "demo":
	default:
		status = "active"
	}
	v.Status = status

	v.Semester = strings.TrimSpace(r.FormValue("semester"))
	if v.Status != "demo" && !semesterPattern.MatchString(v.Semester) {
		errors = append(errors, "Semester must look like 2026-WS or 2026-SS.")
	}

	switch sp := strings.TrimSpace(r.FormValue("study_program")); sp {
	case "BIF", "BWI":
		v.StudyProgram = sp
	default:
		errors = append(errors, "Study program must be BIF or BWI.")
	}

	switch cl := strings.TrimSpace(r.FormValue("course_level")); cl {
	case "PRO-1", "PRO-2":
		v.CourseLevel = cl
	default:
		errors = append(errors, "Course level must be PRO-1 or PRO-2.")
	}

	if uname := strings.TrimSpace(r.FormValue("instructor")); uname != "" {
		var id int64
		if err := database.QueryRow(`SELECT id FROM users WHERE username = ?`, uname).Scan(&id); err != nil {
			errors = append(errors, "Instructor not found.")
		} else {
			v.InstructorID = &id
		}
	}

	if sd, err := parseFormDate(r, "start_date"); err != nil {
		errors = append(errors, "Start date is required (YYYY-MM-DD).")
	} else {
		v.StartDate = sd
	}
	if ed, err := parseFormDate(r, "end_date"); err != nil {
		errors = append(errors, "End date is required (YYYY-MM-DD).")
	} else {
		v.EndDate = ed
	}

	if weeks, err := strconv.Atoi(strings.TrimSpace(r.FormValue("weeks"))); err == nil {
		v.Weeks = weeks
	}

	if excluded := strings.TrimSpace(r.FormValue("excluded_weeks")); excluded != "" {
		for _, part := range strings.FieldsFunc(excluded, func(r rune) bool {
			return r == ',' || r == ';' || r == ' ' || r == '\t' || r == '\n'
		}) {
			n, err := strconv.Atoi(part)
			if err != nil || n < 1 {
				errors = append(errors, "Excluded weeks must be positive week numbers (e.g. 4, 8).")
				break
			}
			v.ExcludedWeeks = append(v.ExcludedWeeks, strconv.Itoa(n))
		}
	}

	if count, err := strconv.Atoi(strings.TrimSpace(r.FormValue("test_date_count"))); err == nil {
		v.TestDateCount = count
	}

	return v, errors
}

// CourseRunCreateGet shows the create form.
func CourseRunCreateGet(database *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireRunAccess(w, r, database, slug)
		if course == nil {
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
				"Values":     runFormValues{},
				"Errors":     []string{},
				"Candidates": instructorCandidates(database, course, nil),
			},
		})
	}
}

// CourseRunCreatePost saves a new course run.
func CourseRunCreatePost(database *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")

		course, _ := requireRunAccess(w, r, database, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		v, errors := parseRunForm(r, database)
		if len(errors) > 0 {
			// Re-render the form with the submitted values and the errors.
			user := MustGetUser(r)
			_, courseUser, _ := LoadCourseAndCourseUser(database, slug, user.ID)
			tmpl.Render(w, "courses/course_run_form.html", PageData{
				User:       user,
				Course:     course,
				CourseUser: courseUser,
				ActiveTab:  "instructor",
				Data: map[string]any{
					"Mode":       "create",
					"Values":     v,
					"Errors":     errors,
					"Candidates": instructorCandidates(database, course, v.InstructorID),
				},
			})
			return
		}

		excludedJSON := "[]"
		if len(v.ExcludedWeeks) > 0 {
			excludedJSON = string(mustJSON(v.ExcludedWeeks))
		}

		_, err := database.Exec(`
			INSERT INTO course_runs (course_id, title, start_date, end_date, weeks,
				excluded_weeks, test_date_count, semester, study_program, course_level,
				instructor_id, status)
			VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
			course.ID, v.Title, v.StartDate, v.EndDate, v.Weeks,
			excludedJSON, v.TestDateCount, v.Semester, v.StudyProgram, v.CourseLevel,
			v.InstructorID, v.Status,
		)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
		http.Redirect(w, r, runListURL(slug), http.StatusFound)
	}
}

// CourseRunEditGet shows the edit form for a single run.
func CourseRunEditGet(database *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireRunAccess(w, r, database, slug)
		if course == nil {
			return
		}

		run, err := getCourseRunForCourse(database, runID, course.ID)
		if err != nil || run == nil {
			http.NotFound(w, r)
			return
		}

		values := runFormValues{
			Title:         run.Title,
			Semester:      run.Semester,
			StudyProgram:  run.StudyProgram,
			CourseLevel:   run.CourseLevel,
			InstructorID:  run.InstructorID,
			Status:        run.Status,
			StartDate:     run.StartDate,
			EndDate:       run.EndDate,
			Weeks:         run.Weeks,
			TestDateCount: run.TestDateCount,
		}
		for _, w := range run.ExcludedWeeks {
			values.ExcludedWeeks = append(values.ExcludedWeeks, strconv.Itoa(w))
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
				"Values":     values,
				"Errors":     []string{},
				"Candidates": instructorCandidates(database, course, run.InstructorID),
			},
		})
	}
}

// CourseRunEditPost saves changes to a course run.
func CourseRunEditPost(database *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)

		course, _ := requireRunAccess(w, r, database, slug)
		if course == nil {
			return
		}

		run, err := getCourseRunForCourse(database, runID, course.ID)
		if err != nil || run == nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		v, errors := parseRunForm(r, database)
		if len(errors) > 0 {
			user := MustGetUser(r)
			_, courseUser, _ := LoadCourseAndCourseUser(database, slug, user.ID)
			tmpl.Render(w, "courses/course_run_form.html", PageData{
				User:       user,
				Course:     course,
				CourseUser: courseUser,
				ActiveTab:  "instructor",
				Data: map[string]any{
					"Mode":       "edit",
					"Run":        run,
					"Values":     v,
					"Errors":     errors,
					"Candidates": instructorCandidates(database, course, v.InstructorID),
				},
			})
			return
		}

		excludedJSON := "[]"
		if len(v.ExcludedWeeks) > 0 {
			excludedJSON = string(mustJSON(v.ExcludedWeeks))
		}

		_, err = database.Exec(`
			UPDATE course_runs
			SET title = ?, start_date = ?, end_date = ?, weeks = ?, excluded_weeks = ?,
			    test_date_count = ?, semester = ?, study_program = ?, course_level = ?,
			    instructor_id = ?, status = ?
			WHERE id = ? AND course_id = ?`,
			v.Title, v.StartDate, v.EndDate, v.Weeks, excludedJSON,
			v.TestDateCount, v.Semester, v.StudyProgram, v.CourseLevel,
			v.InstructorID, v.Status,
			runID, course.ID,
		)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
		http.Redirect(w, r, runListURL(slug), http.StatusFound)
	}
}

// CourseRunTestDates lists a run's test dates and offers recording results,
// exporting registrations and generating new test dates for the run.
func CourseRunTestDates(database *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireRunAccess(w, r, database, slug)
		if course == nil {
			return
		}

		run, err := getCourseRunForCourse(database, runID, course.ID)
		if err != nil || run == nil {
			http.NotFound(w, r)
			return
		}

		type TestDateItem struct {
			models.TestDate
			RegistrationCount int
		}
		tdRows, err := database.Query(`
			SELECT id, course_run_id, scheduled_at, registration_deadline
			FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var testDates []TestDateItem
		if tdRows != nil {
			for tdRows.Next() {
				var td TestDateItem
				tdRows.Scan(&td.ID, &td.CourseRunID, &td.ScheduledAt, &td.RegistrationDeadline)
				database.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ?`, td.ID).Scan(&td.RegistrationCount)
				testDates = append(testDates, td)
			}
			tdRows.Close()
		}
		if testDates == nil {
			testDates = []TestDateItem{}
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

// getCourseRunForCourse loads a run and its instructor, verifying it belongs
// to the given course. Returns nil without error if not found.
func getCourseRunForCourse(database *sql.DB, runID, courseID int64) (*models.CourseRun, error) {
	var run models.CourseRun
	var excludedJSON string
	var instructorID sql.NullInt64
	err := database.QueryRow(`
		SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date,
		       cr.weeks, cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
		       COALESCE(cr.semester, ''), COALESCE(cr.study_program, ''), COALESCE(cr.course_level, ''),
		       cr.instructor_id, COALESCE(cr.status, 'active')
		FROM course_runs cr
		WHERE cr.id = ? AND cr.course_id = ?`, runID, courseID).Scan(
		&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.EndDate,
		&run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
		&run.Semester, &run.StudyProgram, &run.CourseLevel,
		&instructorID, &run.Status,
	)
	if err != nil {
		if err == sql.ErrNoRows {
			return nil, nil
		}
		return nil, err
	}
	json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
	if instructorID.Valid {
		id := instructorID.Int64
		run.InstructorID = &id
		var instructor models.User
		if err := database.QueryRow(`SELECT id, username FROM users WHERE id = ?`, id).Scan(&instructor.ID, &instructor.Username); err == nil {
			run.Instructor = &instructor
		}
	}
	return &run, nil
}
