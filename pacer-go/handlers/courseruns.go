package handlers

import (
	"database/sql"
	"encoding/json"
	"net/http"
	"regexp"
	"sort"
	"strconv"
	"strings"

	"pacer/models"
)

// Run statuses are stored lowercase, exactly as the forms submit them.
var (
	runStatusLabels = map[string]string{
		"active":    "Active",
		"completed": "Completed",
		"demo":      "Demo",
	}
	// Semester format: four-digit year, hyphen, uppercase SS or WS
	// (e.g. 2026-WS). Exempt for demo runs.
	semesterRe = regexp.MustCompile(`^\d{4}-(SS|WS)$`)
)

// requireInstructorOrStaff allows any instructor of the course, or any staff
// user, to manage the course's runs. The assigned-instructor attribute does
// not yet scope access.
func requireInstructorOrStaff(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil
	}
	if user.IsStaff || (cu != nil && cu.IsInstructor) {
		return course, cu
	}
	http.Error(w, "forbidden", http.StatusForbidden)
	return nil, nil
}

// loadCourseRun loads a run belonging to the given course (or nil).
func loadCourseRun(db *sql.DB, runID, courseID int64) (*models.CourseRun, error) {
	var run models.CourseRun
	var excludedJSON string
	err := db.QueryRow(`
		SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks,
		       test_date_count, enrollment_open,
		       semester, study_program, course_level, instructor_id, status
		FROM course_runs WHERE id = ? AND course_id = ?`, runID, courseID).Scan(
		&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.EndDate,
		&run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
		&run.Semester, &run.StudyProgram, &run.CourseLevel, &run.InstructorID, &run.Status,
	)
	if err != nil {
		return nil, err
	}
	json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
	return &run, nil
}

// instructorCandidates returns every active staff user together with every
// instructor of the course, deduplicated and sorted by username. The run's
// currently assigned instructor, if any, is always included even if they no
// longer match either query.
func instructorCandidates(db *sql.DB, courseID, currentInstructorID int64) []models.User {
	seen := map[int64]bool{}
	var candidates []models.User

	add := func(u models.User) {
		if !seen[u.ID] {
			seen[u.ID] = true
			candidates = append(candidates, u)
		}
	}

	rows, err := db.Query(`
		SELECT u.id, u.email, u.username, u.first_name, u.last_name
		FROM users u
		WHERE u.is_active = 1 AND (
			u.is_staff = 1
			OR u.id IN (SELECT user_id FROM course_users WHERE course_id = ? AND is_instructor = 1)
		)
		ORDER BY u.username`, courseID)
	if err == nil {
		for rows.Next() {
			var u models.User
			if err := rows.Scan(&u.ID, &u.Email, &u.Username, &u.FirstName, &u.LastName); err == nil {
				add(u)
			}
		}
		rows.Close()
	}

	if currentInstructorID > 0 && !seen[currentInstructorID] {
		var u models.User
		err := db.QueryRow(`SELECT id, email, username, first_name, last_name FROM users WHERE id = ?`,
			currentInstructorID).Scan(&u.ID, &u.Email, &u.Username, &u.FirstName, &u.LastName)
		if err == nil {
			add(u)
		}
	}
	return candidates
}

// TestDateItem is a test date with its registration count.
type TestDateItem struct {
	models.TestDate
	RegistrationCount int
}

// loadTestDatesWithCounts returns a run's test dates ordered by date, each
// with its number of registrations.
func loadTestDatesWithCounts(db *sql.DB, runID int64) []TestDateItem {
	tdRows, err := db.Query(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, runID)
	if err != nil {
		return nil
	}
	defer tdRows.Close()

	var items []TestDateItem
	for tdRows.Next() {
		var item TestDateItem
		if err := tdRows.Scan(&item.ID, &item.CourseRunID, &item.ScheduledAt, &item.RegistrationDeadline); err != nil {
			continue
		}
		db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ?`, item.ID).Scan(&item.RegistrationCount)
		items = append(items, item)
	}
	return items
}

// courseRunRow is one row of the course-run list.
type courseRunRow struct {
	ID              int64
	Title           string
	Semester        string
	StudyProgram    string
	CourseLevel     string
	InstructorID    int64
	InstructorName  string
	Status          string
	StatusLabel     string
	TestDateCount   int
	EnrollmentCount int
}

// ManageCourseRuns shows the course's runs in one table, with a status
// filter and a scope. The default view shows every run of the course.
func ManageCourseRuns(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}

		statusFilter := strings.ToLower(strings.TrimSpace(r.URL.Query().Get("status")))
		scope := strings.ToLower(strings.TrimSpace(r.URL.Query().Get("scope")))

		rows, err := db.Query(`
			SELECT cr.id, cr.title, cr.semester, cr.study_program, cr.course_level,
			       cr.instructor_id, cr.status,
			       u.username,
			       (SELECT COUNT(*) FROM test_dates td WHERE td.course_run_id = cr.id),
			       (SELECT COUNT(*) FROM course_run_enrollments cre WHERE cre.course_run_id = cr.id)
			FROM course_runs cr
			LEFT JOIN users u ON u.id = cr.instructor_id
			WHERE cr.course_id = ?`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var runRows []courseRunRow
		for rows.Next() {
			var row courseRunRow
			var semester, studyProgram, courseLevel, instructorName sql.NullString
			var instructorID sql.NullInt64
			if err := rows.Scan(&row.ID, &row.Title, &semester, &studyProgram, &courseLevel,
				&instructorID, &row.Status, &instructorName, &row.TestDateCount, &row.EnrollmentCount); err != nil {
				continue
			}
			row.Semester = semester.String
			row.StudyProgram = studyProgram.String
			row.CourseLevel = courseLevel.String
			row.InstructorName = instructorName.String
			if instructorID.Valid {
				row.InstructorID = instructorID.Int64
			}
			if label, ok := runStatusLabels[row.Status]; ok {
				row.StatusLabel = label
			} else {
				row.StatusLabel = row.Status
			}
			runRows = append(runRows, row)
		}

		// Default shows every run of the course; the status filter and the
		// scope narrow it.
		if statusFilter != "" && statusFilter != "all" {
			filtered := runRows[:0]
			for _, row := range runRows {
				if row.Status == statusFilter {
					filtered = append(filtered, row)
				}
			}
			runRows = filtered
		}
		if scope == "my" {
			filtered := runRows[:0]
			for _, row := range runRows {
				if row.InstructorID == user.ID {
					filtered = append(filtered, row)
				}
			}
			runRows = filtered
		}

		// Semester descending (newest first, unset semesters last), then
		// study program ascending, then course level ascending.
		sort.SliceStable(runRows, func(i, j int) bool {
			a, b := runRows[i], runRows[j]
			if (a.Semester == "") != (b.Semester == "") {
				return a.Semester != ""
			}
			if a.Semester != b.Semester {
				return a.Semester > b.Semester
			}
			if a.StudyProgram != b.StudyProgram {
				return a.StudyProgram < b.StudyProgram
			}
			if a.CourseLevel != b.CourseLevel {
				return a.CourseLevel < b.CourseLevel
			}
			return a.ID < b.ID
		})

		statusSelected := statusFilter
		if statusSelected == "" {
			statusSelected = "all"
		}
		scopeSelected := scope
		if scopeSelected == "" {
			scopeSelected = "all"
		}

		tmpl.Render(w, "courses/manage_course_runs.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"CourseRuns":     runRows,
				"StatusSelected": statusSelected,
				"ScopeSelected":  scopeSelected,
			},
		})
	}
}

// courseRunFormValues holds the parsed create/edit form fields.
type courseRunFormValues struct {
	Title         string
	Semester      string
	StudyProgram  string
	CourseLevel   string
	InstructorID  int64
	Status        string
	StartDate     string
	EndDate       string
	Weeks         int
	ExcludedWeeks models.ExcludedWeeks
	TestDateCount int
}

// parseCourseRunForm validates the submitted form. It returns an empty
// message on success.
func parseCourseRunForm(r *http.Request) (courseRunFormValues, string) {
	var v courseRunFormValues
	v.Title = strings.TrimSpace(r.FormValue("title"))
	v.Semester = strings.TrimSpace(r.FormValue("semester"))
	v.StudyProgram = strings.TrimSpace(r.FormValue("study_program"))
	v.CourseLevel = strings.TrimSpace(r.FormValue("course_level"))
	v.Status = strings.ToLower(strings.TrimSpace(r.FormValue("status")))
	v.StartDate = strings.TrimSpace(r.FormValue("start_date"))
	v.EndDate = strings.TrimSpace(r.FormValue("end_date"))

	if v.Status == "" {
		v.Status = "active"
	}
	if _, ok := runStatusLabels[v.Status]; !ok {
		return v, "Status must be one of Active, Completed or Demo."
	}

	if instructorIDStr := strings.TrimSpace(r.FormValue("instructor")); instructorIDStr != "" {
		v.InstructorID, _ = strconv.ParseInt(instructorIDStr, 10, 64)
	}

	// A non-empty semester must match the required format on every status
	// except demo; an empty semester is allowed (the run then shows
	// "Needs review" in the list until a person sets it).
	if v.Semester != "" && v.Status != "demo" && !semesterRe.MatchString(v.Semester) {
		return v, "Semester must look like 2026-WS or 2026-SS."
	}

	if v.StartDate == "" || v.EndDate == "" {
		return v, "Start date and end date are required."
	}

	v.Weeks = 12
	if weeksStr := strings.TrimSpace(r.FormValue("weeks")); weeksStr != "" {
		if weeks, err := strconv.Atoi(weeksStr); err == nil && weeks > 0 {
			v.Weeks = weeks
		}
	}

	v.TestDateCount = 6
	if countStr := strings.TrimSpace(r.FormValue("test_date_count")); countStr != "" {
		if count, err := strconv.Atoi(countStr); err == nil && count >= 0 {
			v.TestDateCount = count
		}
	}

	for _, part := range strings.Split(r.FormValue("excluded_weeks"), ",") {
		if week, err := strconv.Atoi(strings.TrimSpace(part)); err == nil && week > 0 {
			v.ExcludedWeeks = append(v.ExcludedWeeks, week)
		}
	}
	return v, ""
}

// courseRunValuesMap renders form values back into the template.
func courseRunValuesMap(v courseRunFormValues) map[string]any {
	var excluded []string
	for _, week := range v.ExcludedWeeks {
		excluded = append(excluded, strconv.Itoa(week))
	}
	return map[string]any{
		"Title":         v.Title,
		"Semester":      v.Semester,
		"StudyProgram":  v.StudyProgram,
		"CourseLevel":   v.CourseLevel,
		"Instructor":    strconv.FormatInt(v.InstructorID, 10),
		"Status":        v.Status,
		"StartDate":     v.StartDate,
		"EndDate":       v.EndDate,
		"Weeks":         strconv.Itoa(v.Weeks),
		"ExcludedWeeks": strings.Join(excluded, ", "),
		"TestDateCount": strconv.Itoa(v.TestDateCount),
	}
}

// nullableString renders an empty string as SQL NULL.
func nullableString(s string) any {
	if s == "" {
		return nil
	}
	return s
}

// NewCourseRun shows the course-run create form.
func NewCourseRun(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")

		course, cu := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}

		renderCourseRunForm(db, tmpl, w, course, cu, user,
			"/courses/"+slug+"/instructor/courseruns/new", "create",
			courseRunFormValues{Status: "active", Weeks: 12, TestDateCount: 6}, "")
	}
}

// CreateCourseRun creates a course run from the submitted form.
func CreateCourseRun(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")

		course, cu := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		values, msg := parseCourseRunForm(r)
		if msg != "" {
			renderCourseRunForm(db, tmpl, w, course, cu, user,
				"/courses/"+slug+"/instructor/courseruns/new", "create", values, msg)
			return
		}

		var instructorID any
		if values.InstructorID > 0 {
			instructorID = values.InstructorID
		}
		excludedJSON, _ := json.Marshal(values.ExcludedWeeks)

		_, err := db.Exec(`
			INSERT INTO course_runs (course_id, title, start_date, end_date, weeks,
			                        excluded_weeks, test_date_count,
			                        semester, study_program, course_level, instructor_id, status)
			VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
			course.ID, values.Title, values.StartDate, values.EndDate, values.Weeks,
			string(excludedJSON), values.TestDateCount,
			nullableString(values.Semester), nullableString(values.StudyProgram),
			nullableString(values.CourseLevel), instructorID, values.Status,
		)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/", http.StatusFound)
	}
}

// EditCourseRun shows the course-run edit form.
func EditCourseRun(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")

		course, cu := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		renderCourseRunForm(db, tmpl, w, course, cu, user,
			"/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(run.ID, 10)+"/edit/", "edit",
			courseRunFormValues{
				Title:         run.Title,
				Semester:      run.Semester.String,
				StudyProgram:  run.StudyProgram.String,
				CourseLevel:   run.CourseLevel.String,
				InstructorID:  run.InstructorID.Int64,
				Status:        run.Status,
				StartDate:     run.StartDate,
				EndDate:       run.EndDate,
				Weeks:         run.Weeks,
				ExcludedWeeks: run.ExcludedWeeks,
				TestDateCount: run.TestDateCount,
			}, "")
	}
}

// SaveCourseRun updates a course run from the submitted form.
func SaveCourseRun(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, cu := requireInstructorOrStaff(w, r, db, slug)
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

		values, msg := parseCourseRunForm(r)
		if msg != "" {
			renderCourseRunForm(db, tmpl, w, course, cu, user,
				"/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit/", "edit", values, msg)
			return
		}

		var instructorID any
		if values.InstructorID > 0 {
			instructorID = values.InstructorID
		}
		excludedJSON, _ := json.Marshal(values.ExcludedWeeks)

		_, err = db.Exec(`
			UPDATE course_runs SET
				title = ?, semester = ?, study_program = ?, course_level = ?,
				instructor_id = ?, status = ?,
				start_date = ?, end_date = ?, weeks = ?, excluded_weeks = ?, test_date_count = ?
			WHERE id = ? AND course_id = ?`,
			values.Title, nullableString(values.Semester), nullableString(values.StudyProgram),
			nullableString(values.CourseLevel), instructorID, values.Status,
			values.StartDate, values.EndDate, values.Weeks, string(excludedJSON),
			values.TestDateCount, run.ID, course.ID,
		)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/", http.StatusFound)
	}
}

// CourseRunTestDates shows a run's test dates and the actions to record
// results, export registrations and create new test dates.
func CourseRunTestDates(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		testDates := loadTestDatesWithCounts(db, run.ID)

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

// renderCourseRunForm renders the create/edit form with the given values.
func renderCourseRunForm(db *sql.DB, tmpl TemplateRenderer, w http.ResponseWriter, course *models.Course, cu *models.CourseUser, user *models.User, formAction string, mode string, values courseRunFormValues, error_ string) {
	candidates := instructorCandidates(db, course.ID, values.InstructorID)
	tmpl.Render(w, "courses/course_run_form.html", PageData{
		User:       user,
		Course:     course,
		CourseUser: cu,
		Flash:      nil,
		ActiveTab:  "instructor",
		Data: map[string]any{
			"Mode":        mode,
			"FormAction":  formAction,
			"Instructors": candidates,
			"Values":      courseRunValuesMap(values),
			"Error":       error_,
		},
	})
}
