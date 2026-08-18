package handlers

import (
	"database/sql"
	"encoding/json"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"

	"pacer/models"
)

// studyProgramOptions and courseLevelOptions are the allowed values for the
// identity attributes. They are hardcoded here by design; a future change may
// make them configurable, but this one adds no interface for managing them.
var (
	studyProgramOptions = []string{"BIF", "BWI"}
	courseLevelOptions  = []string{"PRO-1", "PRO-2"}
)

var runSemesterPattern = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

const (
	msgSemesterFormat = "Semester must look like 2026-WS or 2026-SS."
	msgTitleRequired  = "Title is required."
	msgStartDate      = "Start date is required (YYYY-MM-DD)."
	msgEndDate        = "End date is required (YYYY-MM-DD)."
	msgStatus         = "Status must be Active, Completed or Demo."
)

// courseRunListItem is one row of the course-run list.
type courseRunListItem struct {
	ID             int64
	Title          string
	Semester       string
	StudyProgram   string
	CourseLevel    string
	Instructor     string
	InstructorSet  bool
	Status         string
	TestDateCount  int
	Enrolled       int
}

// instructorCandidate is one option of the run's instructor select.
type instructorCandidate struct {
	ID       int64
	Username string
}

// loadInstructorCandidates loads every staff user of the application together
// with every instructor of the course, deduplicated, ordered by username.
// The run's currently assigned instructor (if any) is always included, even
// if they are no longer staff or a course instructor.
func loadInstructorCandidates(db *sql.DB, courseID int64, currentInstructorID *int64) []instructorCandidate {
	var out []instructorCandidate
	seen := map[int64]bool{}

	rows, err := db.Query(`
		SELECT DISTINCT u.id, u.username
		FROM users u
		WHERE u.is_staff = 1
		   OR EXISTS (SELECT 1 FROM course_users cu
		             WHERE cu.user_id = u.id AND cu.course_id = ? AND cu.is_instructor = 1)
		ORDER BY u.username ASC`, courseID)
	if err == nil {
		for rows.Next() {
			var c instructorCandidate
			if err := rows.Scan(&c.ID, &c.Username); err == nil {
				out = append(out, c)
				seen[c.ID] = true
			}
		}
		rows.Close()
	}

	if currentInstructorID != nil && !seen[*currentInstructorID] {
		var c instructorCandidate
		err := db.QueryRow(`SELECT id, username FROM users WHERE id = ?`, *currentInstructorID).
			Scan(&c.ID, &c.Username)
		if err == nil {
			out = append(out, c)
		}
	}
	return out
}

// loadCourseRun loads a single run of the course, or nil if not found.
func loadCourseRun(db *sql.DB, runID, courseID int64) *models.CourseRun {
	var run models.CourseRun
	var excludedJSON string
	var instructorID sql.NullInt64
	err := db.QueryRow(`
		SELECT id, course_id, title,
		       IFNULL(semester, ''), IFNULL(study_program, ''), IFNULL(course_level, ''),
		       instructor_id, IFNULL(status, 'active'),
		       start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open
		FROM course_runs WHERE id = ? AND course_id = ?`, runID, courseID).Scan(
		&run.ID, &run.CourseID, &run.Title,
		&run.Semester, &run.StudyProgram, &run.CourseLevel,
		&instructorID, &run.Status,
		&run.StartDate, &run.EndDate, &run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
	)
	if err != nil {
		return nil
	}
	if instructorID.Valid {
		id := instructorID.Int64
		run.InstructorID = &id
	}
	json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
	return &run
}

func defaultRunValues() map[string]string {
	return map[string]string{
		"title":           "",
		"semester":        "",
		"study_program":   "",
		"course_level":    "",
		"instructor":      "",
		"status":          "active",
		"start_date":      "",
		"end_date":        "",
		"weeks":           "12",
		"excluded_weeks":  "",
		"test_date_count": "6",
	}
}

// parseExcludedWeeks turns a comma/space separated week-number string into a slice.
func parseExcludedWeeks(s string) models.ExcludedWeeks {
	var out models.ExcludedWeeks
	for _, part := range strings.FieldsFunc(s, func(r rune) bool {
		return r == ',' || r == ';' || r == ' ' || r == '\t' || r == '\n'
	}) {
		if n, err := strconv.Atoi(strings.TrimSpace(part)); err == nil && n > 0 {
			out = append(out, n)
		}
	}
	return out
}

// runFormValuesFromRequest collects the create/edit form fields.
func runFormValuesFromRequest(r *http.Request) map[string]string {
	return map[string]string{
		"title":           strings.TrimSpace(r.FormValue("title")),
		"semester":        strings.TrimSpace(r.FormValue("semester")),
		"study_program":   r.FormValue("study_program"),
		"course_level":    r.FormValue("course_level"),
		"instructor":      r.FormValue("instructor"),
		"status":          strings.ToLower(strings.TrimSpace(r.FormValue("status"))),
		"start_date":      r.FormValue("start_date"),
		"end_date":        r.FormValue("end_date"),
		"weeks":           strings.TrimSpace(r.FormValue("weeks")),
		"excluded_weeks":  r.FormValue("excluded_weeks"),
		"test_date_count": strings.TrimSpace(r.FormValue("test_date_count")),
	}
}

// validateRunFormValues checks the collected form values. A semester, when
// present, must match the required format — except that a Demo run is exempt
// and may carry any semester, or none. A run without a semester stays unset
// (shown as "Needs review") until one is entered.
func validateRunFormValues(values map[string]string) (map[string]string, string) {
	status := values["status"]
	if status == "" {
		status = "active"
		values["status"] = status
	}
	switch status {
	case "active", "completed", "demo":
	default:
		return values, msgStatus
	}
	if values["title"] == "" {
		return values, msgTitleRequired
	}
	if _, err := time.Parse("2006-01-02", values["start_date"]); err != nil {
		return values, msgStartDate
	}
	if _, err := time.Parse("2006-01-02", values["end_date"]); err != nil {
		return values, msgEndDate
	}
	if status != "demo" && values["semester"] != "" && !runSemesterPattern.MatchString(values["semester"]) {
		return values, msgSemesterFormat
	}
	return values, ""
}

func runWeeks(values map[string]string) int {
	if n, err := strconv.Atoi(values["weeks"]); err == nil && n > 0 {
		return n
	}
	return 12
}

func runTestDateCount(values map[string]string) int {
	if n, err := strconv.Atoi(values["test_date_count"]); err == nil && n > 0 {
		return n
	}
	return 6
}

func runInstructorID(values map[string]string) *int64 {
	s := strings.TrimSpace(values["instructor"])
	if s == "" {
		return nil
	}
	id, err := strconv.ParseInt(s, 10, 64)
	if err != nil {
		return nil
	}
	return &id
}

func nullIfEmpty(s string) interface{} {
	if s == "" {
		return nil
	}
	return s
}

// CreateCourseRunForm shows the create form.
func CreateCourseRunForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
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
				"Creating":    true,
				"RunID":       0,
				"Error":       "",
				"Instructors": loadInstructorCandidates(db, course.ID, nil),
				"Values":      defaultRunValues(),
			},
		})
	}
}

// CreateCourseRunPost saves a new run, then redirects to the list.
func CreateCourseRunPost(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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

		values, errMsg := validateRunFormValues(runFormValuesFromRequest(r))
		if errMsg != "" {
			tmpl.Render(w, "courses/course_run_form.html", PageData{
				User:       user,
				Course:     course,
				CourseUser: cu,
				Flash:      nil,
				ActiveTab:  "instructor",
				Data: map[string]any{
					"Creating":    true,
					"RunID":       0,
					"Error":       errMsg,
					"Instructors": loadInstructorCandidates(db, course.ID, runInstructorID(values)),
					"Values":      values,
				},
			})
			return
		}

		excludedJSON, _ := json.Marshal(parseExcludedWeeks(values["excluded_weeks"]))
		if _, err := db.Exec(`
			INSERT INTO course_runs (course_id, title, semester, study_program, course_level,
			                        instructor_id, status, start_date, end_date, weeks,
			                        excluded_weeks, test_date_count, enrollment_open)
			VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)`,
			course.ID, values["title"],
			nullIfEmpty(values["semester"]), nullIfEmpty(values["study_program"]),
			nullIfEmpty(values["course_level"]),
			runInstructorID(values), values["status"],
			values["start_date"], values["end_date"], runWeeks(values),
			string(excludedJSON), runTestDateCount(values)); err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/", http.StatusFound)
	}
}

// EditCourseRunForm shows the edit form.
func EditCourseRunForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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

		run := loadCourseRun(db, runID, course.ID)
		if run == nil {
			http.NotFound(w, r)
			return
		}

		values := map[string]string{
			"title":           run.Title,
			"semester":        run.Semester,
			"study_program":   run.StudyProgram,
			"course_level":    run.CourseLevel,
			"status":          run.Status,
			"start_date":      run.StartDate,
			"end_date":        run.EndDate,
			"weeks":           strconv.Itoa(run.Weeks),
			"excluded_weeks":  formatExcludedWeeks(run.ExcludedWeeks),
			"test_date_count": strconv.Itoa(run.TestDateCount),
		}
		if run.InstructorID != nil {
			values["instructor"] = strconv.FormatInt(*run.InstructorID, 10)
		}

		tmpl.Render(w, "courses/course_run_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Creating":    false,
				"RunID":       runID,
				"Error":       "",
				"Instructors": loadInstructorCandidates(db, course.ID, run.InstructorID),
				"Values":      values,
			},
		})
	}
}

func formatExcludedWeeks(weeks models.ExcludedWeeks) string {
	parts := make([]string, 0, len(weeks))
	for _, w := range weeks {
		parts = append(parts, strconv.Itoa(w))
	}
	return strings.Join(parts, ",")
}

// EditCourseRunPost saves changes to a run, then redirects to the list.
func EditCourseRunPost(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run := loadCourseRun(db, runID, course.ID)
		if run == nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		values, errMsg := validateRunFormValues(runFormValuesFromRequest(r))
		if errMsg != "" {
			tmpl.Render(w, "courses/course_run_form.html", PageData{
				User:       user,
				Course:     course,
				CourseUser: cu,
				Flash:      nil,
				ActiveTab:  "instructor",
				Data: map[string]any{
					"Creating":    false,
					"RunID":       runID,
					"Error":       errMsg,
					"Instructors": loadInstructorCandidates(db, course.ID, runInstructorID(values)),
					"Values":      values,
				},
			})
			return
		}

		excludedJSON, _ := json.Marshal(parseExcludedWeeks(values["excluded_weeks"]))
		if _, err := db.Exec(`
			UPDATE course_runs SET
				title = ?, semester = ?, study_program = ?, course_level = ?,
				instructor_id = ?, status = ?, start_date = ?, end_date = ?,
				weeks = ?, excluded_weeks = ?, test_date_count = ?
			WHERE id = ? AND course_id = ?`,
			values["title"],
			nullIfEmpty(values["semester"]), nullIfEmpty(values["study_program"]),
			nullIfEmpty(values["course_level"]),
			runInstructorID(values), values["status"],
			values["start_date"], values["end_date"], runWeeks(values),
			string(excludedJSON), runTestDateCount(values),
			runID, course.ID); err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/", http.StatusFound)
	}
}

// testDateRow is one test date of a run, with its registration count.
type testDateRow struct {
	models.TestDate
	RegistrationCount int
}

func loadTestDateRows(db *sql.DB, runID int64) []testDateRow {
	rows, err := db.Query(`
		SELECT id, course_run_id, scheduled_at, registration_deadline,
		       (SELECT COUNT(*) FROM test_registrations tr WHERE tr.test_date_id = td.id)
		FROM test_dates td
		WHERE course_run_id = ?
		ORDER BY scheduled_at ASC`, runID)
	if err != nil {
		return nil
	}
	defer rows.Close()
	var out []testDateRow
	for rows.Next() {
		var td testDateRow
		if err := rows.Scan(&td.ID, &td.CourseRunID, &td.ScheduledAt, &td.RegistrationDeadline, &td.RegistrationCount); err != nil {
			continue
		}
		out = append(out, td)
	}
	return out
}

// RunTestDates shows a run's test dates with actions for recording results,
// exporting registrations and generating new test dates.
func RunTestDates(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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

		run := loadCourseRun(db, runID, course.ID)
		if run == nil {
			http.NotFound(w, r)
			return
		}

		tmpl.Render(w, "courses/course_run_test_dates.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":       run,
				"TestDates": loadTestDateRows(db, runID),
			},
		})
	}
}
