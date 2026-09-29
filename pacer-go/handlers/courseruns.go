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

// semesterFormatRe is the required semester form: four-digit year, hyphen,
// then uppercase SS (summer) or WS (winter). Demo runs are exempt.
var semesterFormatRe = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

const (
	semesterErrorMessage = "Semester must look like 2026-WS or 2026-SS."

	runCreatedMessage = "Course run created."
	runUpdatedMessage = "Course run updated."
)

// Study programs and course levels are fixed for now; a future change may
// make them configurable.
var (
	studyProgramOptions = []string{"BIF", "BWI"}
	courseLevelOptions  = []string{"PRO-1", "PRO-2"}
)

// CourseRunForm is the form state of the create/edit course-run form.
type CourseRunForm struct {
	Title         string
	Semester      string
	StudyProgram  string
	CourseLevel   string
	InstructorID  string // user ID as string, "" if unset
	Status        string // "active", "completed", "demo"; default "active"
	StartDate     string
	EndDate       string
	Weeks         int
	ExcludedWeeks string // comma-separated week numbers, "" if none
	TestDateCount int
}

// InstructorOption is one candidate for the run's assigned instructor.
type InstructorOption struct {
	ID   int64
	Text string
}

// CourseRunListItem is one row of the course-run list.
type CourseRunListItem struct {
	ID            int64
	Title         string
	Semester      string
	StudyProgram  string
	CourseLevel   string
	Instructor    string
	Status        string
	StatusLabel   string
	TestDateCount int
	EnrolledCount int
}

const courseRunColumns = `
	cr.id, cr.title,
	cr.semester, cr.study_program, cr.course_level,
	cr.instructor_id, cr.status,
	cr.start_date, cr.end_date, cr.weeks, cr.excluded_weeks,
	cr.test_date_count, cr.enrollment_open`

// loadCourseRun loads a run that belongs to the given course (error otherwise).
func loadCourseRun(db *sql.DB, courseID, runID int64) (models.CourseRun, error) {
	var run models.CourseRun
	var excludedJSON string
	err := db.QueryRow(`
		SELECT `+courseRunColumns+`
		FROM course_runs cr WHERE cr.id = ? AND cr.course_id = ?`, runID, courseID).Scan(
		&run.ID, &run.Title,
		&run.Semester, &run.StudyProgram, &run.CourseLevel,
		&run.InstructorID, &run.Status,
		&run.StartDate, &run.EndDate, &run.Weeks, &excludedJSON,
		&run.TestDateCount, &run.EnrollmentOpen,
	)
	if err != nil {
		return run, err
	}
	json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
	return run, nil
}

// loadInstructorCandidates returns every staff user of the application
// together with every instructor of the course, sorted by visible text.
// Any extra IDs (e.g. the run's currently assigned instructor) are included.
func loadInstructorCandidates(db *sql.DB, courseID int64, extraIDs ...int64) []InstructorOption {
	rows, err := db.Query(`
		SELECT u.id, u.username, u.email
		FROM users u
		WHERE u.is_active = 1 AND (
			u.is_staff = 1
			OR EXISTS (SELECT 1 FROM course_users cu WHERE cu.user_id = u.id AND cu.course_id = ? AND cu.is_instructor = 1)
		)`, courseID)
	if err != nil {
		return nil
	}

	options := make([]InstructorOption, 0)
	seen := make(map[int64]bool)
	add := func(id int64, username, email string) {
		if id == 0 || seen[id] {
			return
		}
		seen[id] = true
		text := strings.TrimSpace(username)
		if text == "" {
			text = email
		}
		options = append(options, InstructorOption{ID: id, Text: text})
	}

	for rows.Next() {
		var u models.User
		if err := rows.Scan(&u.ID, &u.Username, &u.Email); err != nil {
			continue
		}
		add(u.ID, u.Username, u.Email)
	}
	rows.Close()

	for _, id := range extraIDs {
		if id == 0 || seen[id] {
			continue
		}
		var username, email string
		db.QueryRow(`SELECT username, email FROM users WHERE id = ?`, id).Scan(&username, &email)
		add(id, username, email)
	}

	// Keep a stable, deterministic order: candidates by visible text.
	for i := 1; i < len(options); i++ {
		for j := i; j > 0 && options[j].Text < options[j-1].Text; j-- {
			options[j], options[j-1] = options[j-1], options[j]
		}
	}
	return options
}

// optionsWithCurrent makes sure a form's current value is always offered,
// even if it is outside the fixed option list.
func optionsWithCurrent(allowed []string, current string) []string {
	out := make([]string, 0, len(allowed)+1)
	seen := make(map[string]bool, len(allowed))
	for _, v := range allowed {
		seen[v] = true
		out = append(out, v)
	}
	if current != "" && !seen[current] {
		out = append(out, current)
	}
	return out
}

// --- List ----------------------------------------------------------------

// CourseRunList shows every run of the course in one sortable, filterable
// table. Defaults: status = All, scope = All runs.
func CourseRunList(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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
		if statusFilter != "all" && statusFilter != "active" && statusFilter != "completed" && statusFilter != "demo" {
			statusFilter = "all"
		}
		scope := r.URL.Query().Get("scope")
		if scope != "mine" && scope != "all" {
			scope = "all"
		}

		query := `
			SELECT cr.id, cr.title,
			       cr.semester, cr.study_program, cr.course_level,
			       u.username,
			       cr.status,
			       (SELECT COUNT(*) FROM test_dates td WHERE td.course_run_id = cr.id),
			       (SELECT COUNT(*) FROM course_run_enrollments cre WHERE cre.course_run_id = cr.id)
			FROM course_runs cr
			LEFT JOIN users u ON u.id = cr.instructor_id
			WHERE cr.course_id = ?`
		args := []any{course.ID}
		if statusFilter != "all" {
			query += ` AND cr.status = ?`
			args = append(args, statusFilter)
		}
		if scope == "mine" {
			query += ` AND cr.instructor_id = ?`
			args = append(args, user.ID)
		}
		query += ` ORDER BY (cr.semester IS NULL) ASC, cr.semester DESC,
				 COALESCE(cr.study_program, '') ASC, COALESCE(cr.course_level, '') ASC, cr.id ASC`

		rows, err := db.Query(query, args...)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var items []CourseRunListItem
		for rows.Next() {
			var it CourseRunListItem
			var semester, studyProgram, courseLevel, username sql.NullString
			if err := rows.Scan(
				&it.ID, &it.Title,
				&semester, &studyProgram, &courseLevel,
				&username,
				&it.Status,
				&it.TestDateCount, &it.EnrolledCount,
			); err != nil {
				continue
			}
			it.Semester = semester.String
			it.StudyProgram = studyProgram.String
			it.CourseLevel = courseLevel.String
			it.Instructor = username.String

			// Display label for the status badge (stored value is lowercase).
			it.StatusLabel = "Active"
			switch it.Status {
			case "completed":
				it.StatusLabel = "Completed"
			case "demo":
				it.StatusLabel = "Demo"
			}
			if it.Status == "" {
				it.Status = "active"
			}
			items = append(items, it)
		}

		tmpl.Render(w, "courses/manage_course_runs.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Runs":         items,
				"StatusFilter": statusFilter,
				"Scope":        scope,
			},
		})
	}
}

// --- Create / edit forms ---------------------------------------------------

// readRunForm reads the create/edit form fields from the request.
func readRunForm(r *http.Request) CourseRunForm {
	f := CourseRunForm{
		Title:         strings.TrimSpace(r.FormValue("title")),
		Semester:      strings.TrimSpace(r.FormValue("semester")),
		StudyProgram:  strings.TrimSpace(r.FormValue("study_program")),
		CourseLevel:   strings.TrimSpace(r.FormValue("course_level")),
		Status:        strings.ToLower(strings.TrimSpace(r.FormValue("status"))),
		StartDate:     strings.TrimSpace(r.FormValue("start_date")),
		EndDate:       strings.TrimSpace(r.FormValue("end_date")),
		ExcludedWeeks: strings.TrimSpace(r.FormValue("excluded_weeks")),
	}
	if id := strings.TrimSpace(r.FormValue("instructor")); id != "" {
		if _, err := strconv.ParseInt(id, 10, 64); err == nil {
			f.InstructorID = id
		}
	}
	if w, err := strconv.Atoi(strings.TrimSpace(r.FormValue("weeks"))); err == nil && w > 0 {
		f.Weeks = w
	}
	if f.Weeks <= 0 {
		f.Weeks = 12
	}
	if c, err := strconv.Atoi(strings.TrimSpace(r.FormValue("test_date_count"))); err == nil && c > 0 {
		f.TestDateCount = c
	}
	if f.TestDateCount <= 0 {
		f.TestDateCount = 6
	}
	if f.Status != "active" && f.Status != "completed" && f.Status != "demo" {
		f.Status = "active"
	}
	return f
}

// validateRunForm checks the form against the spec's rules. Returns a
// user-facing error message, empty when valid. A run may be missing any
// identity attribute (surfaced as "Needs review" in the list); when a
// semester is present it must match the required form — except on Demo
// runs, where any value (or none) is accepted.
func validateRunForm(f CourseRunForm) string {
	if f.Semester != "" && f.Status != "demo" && !semesterFormatRe.MatchString(f.Semester) {
		return semesterErrorMessage
	}
	if f.StartDate == "" {
		return "Start date is required."
	}
	if _, err := time.Parse("2006-01-02", f.StartDate); err != nil {
		return "Start date must be a valid date (YYYY-MM-DD)."
	}
	if f.EndDate == "" {
		return "End date is required."
	}
	if _, err := time.Parse("2006-01-02", f.EndDate); err != nil {
		return "End date must be a valid date (YYYY-MM-DD)."
	}
	return ""
}

// runFormErrorData builds the template data for re-rendering the form with
// the submitted values and a validation error.
func runFormHandlerData(slug string, heading, action string, form CourseRunForm,
	options []InstructorOption, errorText string) map[string]any {
	return map[string]any{
		"Form":              form,
		"Heading":           heading,
		"Action":            action,
		"Error":             errorText,
		"InstructorOptions": options,
		"StudyPrograms":     optionsWithCurrent(studyProgramOptions, form.StudyProgram),
		"CourseLevels":      optionsWithCurrent(courseLevelOptions, form.CourseLevel),
	}
}

// CourseRunCreateForm renders the create form.
func CourseRunCreateForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		form := CourseRunForm{
			Status:        "active",
			Weeks:         12,
			TestDateCount: 6,
		}
		tmpl.Render(w, "courses/course_run_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: runFormHandlerData(slug, "Create course run",
				"/courses/"+slug+"/instructor/courseruns/new",
				form, loadInstructorCandidates(db, course.ID), ""),
		})
	}
}

// CourseRunCreatePost saves a new run and redirects to the list.
func CourseRunCreatePost(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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

		form := readRunForm(r)
		if msg := validateRunForm(form); msg != "" {
			tmpl.Render(w, "courses/course_run_form.html", PageData{
				User:       user,
				Course:     course,
				CourseUser: cu,
				ActiveTab:  "instructor",
				Data: runFormHandlerData(slug, "Create course run",
					"/courses/"+slug+"/instructor/courseruns/new",
					form, loadInstructorCandidates(db, course.ID, parseInt64(form.InstructorID)), msg),
			})
			return
		}

		instructorID := sql.NullInt64{}
		if id := parseInt64(form.InstructorID); id != 0 {
			instructorID = sql.NullInt64{Int64: id, Valid: true}
		}

		res, err := db.Exec(`
			INSERT INTO course_runs (course_id, title, start_date, end_date, weeks, excluded_weeks,
			                        test_date_count, enrollment_open,
			                        semester, study_program, course_level, instructor_id, status)
			VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)`,
			course.ID, form.Title, form.StartDate, form.EndDate, form.Weeks,
			marshalExcludedWeeks(form.ExcludedWeeks), form.TestDateCount,
			nullIfEmpty(form.Semester), nullIfEmpty(form.StudyProgram), nullIfEmpty(form.CourseLevel),
			instructorID, form.Status,
		)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		runID, _ := res.LastInsertId()

		servicesLogActivity(db, user.ID, course.ID, "run.created", runID)
		SetFlash(w, FlashMessage{Type: "success", Message: runCreatedMessage})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
	}
}

// CourseRunEditForm renders the edit form for one run.
func CourseRunEditForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		if err != nil {
			http.NotFound(w, r)
			return
		}

		run, err := loadCourseRun(db, course.ID, runID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		form := CourseRunForm{
			Title:         run.Title,
			Semester:      run.Semester.String,
			StudyProgram:  run.StudyProgram.String,
			CourseLevel:   run.CourseLevel.String,
			StartDate:     run.StartDate,
			EndDate:       run.EndDate,
			Weeks:         run.Weeks,
			TestDateCount: run.TestDateCount,
			Status:        run.Status,
		}
		if form.Status == "" {
			form.Status = "active"
		}
		if run.InstructorID.Valid {
			form.InstructorID = strconv.FormatInt(run.InstructorID.Int64, 10)
		}
		for i, week := range run.ExcludedWeeks {
			if i > 0 {
				form.ExcludedWeeks += ","
			}
			form.ExcludedWeeks += strconv.Itoa(week)
		}

		tmpl.Render(w, "courses/course_run_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: runFormHandlerData(slug, "Edit course run",
				"/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit",
				form, loadInstructorCandidates(db, course.ID, parseInt64(form.InstructorID)), ""),
		})
	}
}

// CourseRunEditPost saves changes to a run and redirects to the list.
func CourseRunEditPost(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		if err != nil {
			http.NotFound(w, r)
			return
		}
		run, runErr := loadCourseRun(db, course.ID, runID)
		if runErr != nil {
			http.NotFound(w, r)
			return
		}
		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		form := readRunForm(r)
		if msg := validateRunForm(form); msg != "" {
			extra := []int64{parseInt64(form.InstructorID)}
			if run.InstructorID.Valid {
				extra = append(extra, run.InstructorID.Int64)
			}
			tmpl.Render(w, "courses/course_run_form.html", PageData{
				User:       user,
				Course:     course,
				CourseUser: cu,
				ActiveTab:  "instructor",
				Data: runFormHandlerData(slug, "Edit course run",
					"/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit",
					form, loadInstructorCandidates(db, course.ID, extra...), msg),
			})
			return
		}

		instructorID := sql.NullInt64{}
		if id := parseInt64(form.InstructorID); id != 0 {
			instructorID = sql.NullInt64{Int64: id, Valid: true}
		}

		if _, err := db.Exec(`
			UPDATE course_runs SET
				title = ?, start_date = ?, end_date = ?, weeks = ?, excluded_weeks = ?,
				test_date_count = ?,
				semester = ?, study_program = ?, course_level = ?, instructor_id = ?, status = ?
			WHERE id = ? AND course_id = ?`,
			form.Title, form.StartDate, form.EndDate, form.Weeks,
			marshalExcludedWeeks(form.ExcludedWeeks), form.TestDateCount,
			nullIfEmpty(form.Semester), nullIfEmpty(form.StudyProgram), nullIfEmpty(form.CourseLevel),
			instructorID, form.Status,
			runID, course.ID,
		); err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		servicesLogActivity(db, user.ID, course.ID, "run.updated", runID)
		SetFlash(w, FlashMessage{Type: "success", Message: runUpdatedMessage})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
	}
}

// TestDateItem is one test date of a run together with its registration count.
type TestDateItem struct {
	TestDate          models.TestDate
	RegistrationCount int
}

// loadRunTestDates loads a run's test dates in chronological order with the
// number of registrations recorded for each.
func loadRunTestDates(db *sql.DB, runID int64) []TestDateItem {
	rows, err := db.Query(`
		SELECT id, course_run_id, scheduled_at, registration_deadline
		FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, runID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var items []TestDateItem
	for rows.Next() {
		var item TestDateItem
		if err := rows.Scan(&item.TestDate.ID, &item.TestDate.CourseRunID,
			&item.TestDate.ScheduledAt, &item.TestDate.RegistrationDeadline); err != nil {
			continue
		}
		db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ?`, item.TestDate.ID).
			Scan(&item.RegistrationCount)
		items = append(items, item)
	}
	return items
}

// --- Run overview ----------------------------------------------------------

// CourseRunParticipantRow is one row of a run overview participant table,
// with the same per-participant figures the course-wide overview used to
// show, now scoped to one run's roster.
type CourseRunParticipantRow struct {
	User        models.User
	Pace        string
	UnitsDone   int
	TotalUnits  int
	TestsPassed int
	TotalTests  int
	Failed      int
	NextUnit    string
	NextTest    string
	Status      string // "On track", "Behind" or "At risk"
}

// loadCourseTotals returns the course's unit and test counts.
func loadCourseTotals(db *sql.DB, courseID int64) (int, int) {
	var totalUnits, totalTests int
	db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, courseID).Scan(&totalUnits)
	db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id = ?`, courseID).Scan(&totalTests)
	return totalUnits, totalTests
}

// participantStatusLabel maps the RAG status to its display label.
func participantStatusLabel(status string) string {
	switch status {
	case services.ParticipantYellow:
		return "Behind"
	case services.ParticipantRed:
		return "At risk"
	default:
		return "On track"
	}
}

// loadRunParticipants returns exactly the participants enrolled in the run,
// with their completion figures, next unit/test and overall status.
func loadRunParticipants(db *sql.DB, courseID, runID int64) []CourseRunParticipantRow {
	rows, err := db.Query(`
		SELECT u.id, u.username, u.email, u.first_name, u.last_name,
		       COALESCE(cu.pace, 'normal')
		FROM course_run_enrollments cre
		JOIN users u ON u.id = cre.user_id
		LEFT JOIN course_users cu ON cu.user_id = u.id AND cu.course_id = ?
		WHERE cre.course_run_id = ?
		ORDER BY u.last_name ASC, u.first_name ASC, u.email ASC`, courseID, runID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	totalUnits, totalTests := loadCourseTotals(db, courseID)
	pc := services.NewProgressCalculator(db, models.Course{ID: courseID})

	participants := make([]CourseRunParticipantRow, 0)
	for rows.Next() {
		var p CourseRunParticipantRow
		if err := rows.Scan(&p.User.ID, &p.User.Username, &p.User.Email,
			&p.User.FirstName, &p.User.LastName, &p.Pace); err != nil {
			continue
		}
		p.TotalUnits = totalUnits
		p.TotalTests = totalTests

		db.QueryRow(`
			SELECT COUNT(*) FROM unit_progress up
			JOIN units u ON u.id = up.unit_id
			WHERE up.user_id = ? AND u.course_id = ? AND up.finished_at IS NOT NULL`,
			p.User.ID, courseID).Scan(&p.UnitsDone)
		db.QueryRow(`
			SELECT COUNT(*) FROM test_results tr
			JOIN test_registrations trr ON trr.id = tr.test_registration_id
			JOIN tests t ON t.id = trr.test_id
			WHERE trr.user_id = ? AND t.course_id = ? AND tr.passed = 1`,
			p.User.ID, courseID).Scan(&p.TestsPassed)
		db.QueryRow(`
			SELECT COUNT(*) FROM test_results tr
			JOIN test_registrations trr ON trr.id = tr.test_registration_id
			JOIN tests t ON t.id = trr.test_id
			WHERE trr.user_id = ? AND t.course_id = ? AND tr.passed = 0`,
			p.User.ID, courseID).Scan(&p.Failed)
		if err := db.QueryRow(`
			SELECT u.title FROM units u
			WHERE u.course_id = ? AND NOT EXISTS (
				SELECT 1 FROM unit_progress up
				WHERE up.unit_id = u.id AND up.user_id = ? AND up.finished_at IS NOT NULL)
			ORDER BY u.running_number ASC LIMIT 1`,
			courseID, p.User.ID).Scan(&p.NextUnit); err != nil {
			p.NextUnit = ""
		}
		if err := db.QueryRow(`
			SELECT t.title FROM tests t
			WHERE t.course_id = ? AND NOT EXISTS (
				SELECT 1 FROM test_results tr
				JOIN test_registrations trr ON trr.id = tr.test_registration_id
				WHERE trr.test_id = t.id AND trr.user_id = ? AND tr.passed = 1)
			ORDER BY t.running_number ASC LIMIT 1`,
			courseID, p.User.ID).Scan(&p.NextTest); err != nil {
			p.NextTest = ""
		}

		status, _ := pc.ParticipantStatus(p.User.ID, p.Pace)
		p.Status = participantStatusLabel(status)

		participants = append(participants, p)
	}
	return participants
}

// CourseRunOverview is the run's own overview: it lists exactly the
// participants enrolled in this run, each with their completion figures,
// next unit/test and overall status.
func CourseRunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID := parseInt64(runIDStr)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadCourseRun(db, course.ID, runID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// The run's assigned instructor, if any.
		var instructorName string
		if run.InstructorID.Valid {
			var username, email string
			db.QueryRow(`SELECT username, email FROM users WHERE id = ?`, run.InstructorID.Int64).Scan(&username, &email)
			if strings.TrimSpace(username) == "" {
				instructorName = email
			} else {
				instructorName = username
			}
		}

		participants := loadRunParticipants(db, course.ID, runID)

		// CSV export
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="run_overview_%d.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Email", "Username", "Units Done", "Total Units",
				"Tests Passed", "Total Tests", "Failed", "Next Unit", "Next Test", "Status"})
			for _, p := range participants {
				cw.Write([]string{
					p.User.Email, p.User.Username,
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
				"Run":            run,
				"StatusLabel":    run.StatusLabel(),
				"InstructorName": instructorName,
				"Participants":   participants,
			},
		})
	}
}

// --- Run enrollments page -----------------------------------------------------

// EnrollOption is one participant offered for enrollment in the run.
type EnrollOption struct {
	ID   int64
	Text string // "<username> (<email>)"
}

// EnrolledMember is one participant enrolled in the run.
type EnrolledMember struct {
	User models.User
}

// loadEnrollOptions returns the course's participants who are not already
// enrolled in the run, each shown as "<username> (<email>)".
func loadEnrollOptions(db *sql.DB, courseID, runID int64) []EnrollOption {
	rows, err := db.Query(`
		SELECT u.id, u.username, u.email
		FROM course_users cu
		JOIN users u ON u.id = cu.user_id
		WHERE cu.course_id = ? AND cu.is_participant = 1
		  AND u.id NOT IN (SELECT user_id FROM course_run_enrollments WHERE course_run_id = ?)
		ORDER BY u.last_name ASC, u.first_name ASC, u.email ASC`, courseID, runID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	options := make([]EnrollOption, 0)
	for rows.Next() {
		var o EnrollOption
		var username, email string
		if err := rows.Scan(&o.ID, &username, &email); err != nil {
			continue
		}
		if username == "" {
			o.Text = email
		} else {
			o.Text = username + " (" + email + ")"
		}
		options = append(options, o)
	}
	return options
}

// loadEnrolledMembers returns the participants enrolled in the run.
func loadEnrolledMembers(db *sql.DB, runID int64) []EnrolledMember {
	rows, err := db.Query(`
		SELECT u.id, u.username, u.email, u.first_name, u.last_name
		FROM course_run_enrollments cre
		JOIN users u ON u.id = cre.user_id
		WHERE cre.course_run_id = ?
		ORDER BY u.last_name ASC, u.first_name ASC, u.email ASC`, runID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	members := make([]EnrolledMember, 0)
	for rows.Next() {
		var m EnrolledMember
		if err := rows.Scan(&m.User.ID, &m.User.Username, &m.User.Email,
			&m.User.FirstName, &m.User.LastName); err != nil {
			continue
		}
		members = append(members, m)
	}
	return members
}

// CourseRunEnrollments is the run's own enrollments page: it lists the
// participants enrolled in this run and offers enrolling a course participant
// who is not already in the run, and removing one who is.
func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID := parseInt64(r.PathValue("id"))
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadCourseRun(db, course.ID, runID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		tmpl.Render(w, "courses/course_run_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":        run,
				"Members":    loadEnrolledMembers(db, runID),
				"Candidates": loadEnrollOptions(db, course.ID, runID),
			},
		})
	}
}

// CourseRunEnrollPost enrolls a course participant in the run.
func CourseRunEnrollPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID := parseInt64(runIDStr)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		redirectBack := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/enrollments"

		run, err := loadCourseRun(db, course.ID, runID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		courseUserID := parseInt64(r.FormValue("course_user_id"))
		if courseUserID == 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Select a participant to enroll."})
			http.Redirect(w, r, redirectBack, http.StatusFound)
			return
		}

		var exists int
		db.QueryRow(`SELECT COUNT(*) FROM course_users WHERE course_id = ? AND user_id = ? AND is_participant = 1`,
			course.ID, courseUserID).Scan(&exists)
		if exists == 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, redirectBack, http.StatusFound)
			return
		}

		var already int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`,
			runID, courseUserID).Scan(&already)
		if already > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant is already in this run."})
			http.Redirect(w, r, redirectBack, http.StatusFound)
			return
		}

		if _, err := db.Exec(`
			INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id, sequence)
			VALUES (?, ?, 1)`, courseUserID, runID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll participant in run."})
			http.Redirect(w, r, redirectBack, http.StatusFound)
			return
		}

		var username string
		db.QueryRow(`SELECT username FROM users WHERE id = ?`, courseUserID).Scan(&username)
		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, run.Title)})
		http.Redirect(w, r, redirectBack, http.StatusFound)
	}
}

// CourseRunUnenrollPost removes a participant from the run.
func CourseRunUnenrollPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID := parseInt64(runIDStr)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		redirectBack := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/enrollments"

		run, err := loadCourseRun(db, course.ID, runID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		targetUserID := parseInt64(r.PathValue("user_id"))
		if targetUserID == 0 {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		var username string
		if err := db.QueryRow(`
			SELECT u.username FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.course_run_id = ? AND cre.user_id = ?`, runID, targetUserID).Scan(&username); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not in this run."})
			http.Redirect(w, r, redirectBack, http.StatusFound)
			return
		}

		if _, err := db.Exec(`DELETE FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`,
			runID, targetUserID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not remove participant from run."})
			http.Redirect(w, r, redirectBack, http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, run.Title)})
		http.Redirect(w, r, redirectBack, http.StatusFound)
	}
}

// --- Run test-dates page ----------------------------------------------------

// CourseRunTestDates is the run's own test-dates page: it lists the run's
// test dates and offers recording results, exporting registrations and
// generating new test dates from within the page.
func CourseRunTestDates(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		if err != nil {
			http.NotFound(w, r)
			return
		}

		run, err := loadCourseRun(db, course.ID, runID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		items := loadRunTestDates(db, runID)

		tmpl.Render(w, "courses/course_run_testdates.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":       run,
				"TestDates": items,
			},
		})
	}
}

// --- small helpers -----------------------------------------------------------

func parseInt64(s string) int64 {
	v, err := strconv.ParseInt(strings.TrimSpace(s), 10, 64)
	if err != nil {
		return 0
	}
	return v
}

func nullIfEmpty(s string) any {
	if strings.TrimSpace(s) == "" {
		return nil
	}
	return s
}

// marshalExcludedWeeks serializes a comma-separated list of week numbers
// into the JSON shape stored in excluded_weeks.
func marshalExcludedWeeks(csv string) string {
	weeks := models.ExcludedWeeks{}
	for _, part := range strings.Split(csv, ",") {
		if n, err := strconv.Atoi(strings.TrimSpace(part)); err == nil && n > 0 {
			weeks = append(weeks, n)
		}
	}
	if len(weeks) == 0 {
		return "[]"
	}
	data, err := json.Marshal(weeks)
	if err != nil {
		return "[]"
	}
	return string(data)
}

// servicesLogActivity records the action in the activity log (best effort).
func servicesLogActivity(db *sql.DB, userID, courseID int64, activityType string, runID int64) {
	db.Exec(`
		INSERT INTO activity_log (user_id, course_id, activity_type, entity_type, entity_id)
		VALUES (?, ?, ?, 'course_run', ?)`,
		userID, courseID, activityType, runID)
}
