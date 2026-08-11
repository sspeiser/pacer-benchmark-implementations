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

var semesterFormat = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

const semesterFormatError = "Semester must look like 2026-WS or 2026-SS."

var studyPrograms = []string{"BIF", "BWI"}
var courseLevels = []string{"PRO-1", "PRO-2"}

const enrollmentPermissionMessage = "Only instructors can change enrollments."

// canManageRuns reports whether the user may create/edit course runs or change
// enrollments: any instructor of the course, or any staff user.
func canManageRuns(user *models.User, cu *models.CourseUser) bool {
	return (cu != nil && cu.IsInstructor) || user.IsStaff
}

// requireRunManager checks that the current user may manage course runs:
// any instructor of the course, or any staff user.
func requireRunManager(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil
	}
	if !canManageRuns(user, cu) {
		http.Error(w, "forbidden", http.StatusForbidden)
		return nil, nil
	}
	return course, cu
}

// requireRunViewer checks that the current user may view a run's pages: any
// member of the course (participant or instructor), or any staff user.
// Mutating controls stay limited to canManageRuns.
func requireRunViewer(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil
	}
	if cu == nil && !user.IsStaff {
		http.Error(w, "forbidden", http.StatusForbidden)
		return nil, nil
	}
	return course, cu
}

// requireEnrollmentManager guards the enrollment mutations. A course member
// without instructor rights is redirected back to the enrollments page with
// the exact refusal message instead of a bare 403.
func requireEnrollmentManager(w http.ResponseWriter, r *http.Request, db *sql.DB, slug, runIDStr string) *models.Course {
	course, cu := requireRunViewer(w, r, db, slug)
	if course == nil {
		return nil
	}
	if !canManageRuns(MustGetUser(r), cu) {
		SetFlash(w, FlashMessage{Type: "error", Message: enrollmentPermissionMessage})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusFound)
		return nil
	}
	return course
}

// loadCourseRun loads a run by ID scoped to the course.
func loadCourseRun(db *sql.DB, runID, courseID int64) (*models.CourseRun, error) {
	var run models.CourseRun
	var excludedJSON string
	var semester, studyProgram, courseLevel sql.NullString
	var instructorID sql.NullInt64
	err := db.QueryRow(`
		SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks,
		       test_date_count, enrollment_open, semester, study_program, course_level,
		       instructor_id, status
		FROM course_runs WHERE id = ? AND course_id = ?`, runID, courseID).Scan(
		&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.EndDate,
		&run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
		&semester, &studyProgram, &courseLevel, &instructorID, &run.Status,
	)
	if err != nil {
		return nil, err
	}
	json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
	run.Semester = semester.String
	run.StudyProgram = studyProgram.String
	run.CourseLevel = courseLevel.String
	if instructorID.Valid {
		id := instructorID.Int64
		run.InstructorID = &id
	}
	return &run, nil
}

// instructorCandidate is one option of the run instructor select.
type instructorCandidate struct {
	ID       int64
	Username string
}

// loadInstructorCandidates returns every staff user together with every
// instructor of the course; currentID (if non-zero) is always included so an
// already-assigned instructor stays selectable.
func loadInstructorCandidates(db *sql.DB, courseID, currentID int64) []instructorCandidate {
	rows, err := db.Query(`
		SELECT u.id, u.username FROM users u
		WHERE u.is_staff = 1
		   OR EXISTS (SELECT 1 FROM course_users cu
		              WHERE cu.user_id = u.id AND cu.course_id = ? AND cu.is_instructor = 1)
		   OR u.id = ?
		ORDER BY u.username`, courseID, currentID)
	if err != nil {
		return nil
	}
	defer rows.Close()
	var candidates []instructorCandidate
	for rows.Next() {
		var c instructorCandidate
		if err := rows.Scan(&c.ID, &c.Username); err == nil {
			candidates = append(candidates, c)
		}
	}
	return candidates
}

// ManageCourseRuns shows the course runs list.
func ManageCourseRuns(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireRunManager(w, r, db, slug)
		if course == nil {
			return
		}

		statusFilter := r.URL.Query().Get("status")
		switch statusFilter {
		case "active", "completed", "demo":
		default:
			statusFilter = "all"
		}
		scope := r.URL.Query().Get("scope")
		if scope != "mine" {
			scope = "all"
		}

		query := `
			SELECT cr.id, cr.title, cr.start_date, cr.end_date,
			       COALESCE(cr.semester, ''), COALESCE(cr.study_program, ''),
			       COALESCE(cr.course_level, ''), COALESCE(u.username, ''), cr.status,
			       (SELECT COUNT(*) FROM test_dates td WHERE td.course_run_id = cr.id),
			       (SELECT COUNT(*) FROM course_run_enrollments e
			        JOIN users eu ON eu.id = e.user_id
			        WHERE e.course_run_id = cr.id AND eu.is_staff = 0)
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
		query += `
			ORDER BY CASE WHEN cr.semester IS NULL OR cr.semester = '' THEN 1 ELSE 0 END,
			         cr.semester DESC, cr.study_program ASC, cr.course_level ASC`

		rows, err := db.Query(query, args...)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type RunRow struct {
			ID             int64
			Title          string
			StartDate      string
			EndDate        string
			Semester       string
			StudyProgram   string
			CourseLevel    string
			InstructorName string
			Status         string
			StatusLabel    string
			TestDateCount  int
			EnrolledCount  int
			NeedsReview    bool
		}
		var runRows []RunRow
		for rows.Next() {
			var row RunRow
			if err := rows.Scan(
				&row.ID, &row.Title, &row.StartDate, &row.EndDate,
				&row.Semester, &row.StudyProgram, &row.CourseLevel,
				&row.InstructorName, &row.Status,
				&row.TestDateCount, &row.EnrolledCount,
			); err != nil {
				continue
			}
			row.StatusLabel = (&models.CourseRun{Status: row.Status}).StatusLabel()
			// Flagged while any of instructor, study program or course level is
			// missing; setting all three through the edit form clears the flag.
			row.NeedsReview = row.StudyProgram == "" || row.CourseLevel == "" || row.InstructorName == ""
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

// runFormData renders the create/edit form for a run.
func renderCourseRunForm(w http.ResponseWriter, r *http.Request, db *sql.DB, tmpl TemplateRenderer,
	course *models.Course, cu *models.CourseUser, run *models.CourseRun, heading, action string) {
	user := MustGetUser(r)
	flash := ConsumeFlash(w, r)

	var currentInstructor int64
	if run.InstructorID != nil {
		currentInstructor = *run.InstructorID
	}
	candidates := loadInstructorCandidates(db, course.ID, currentInstructor)

	var excludedParts []string
	for _, wk := range run.ExcludedWeeks {
		excludedParts = append(excludedParts, strconv.Itoa(wk))
	}

	tmpl.Render(w, "courses/course_run_form.html", PageData{
		User:       user,
		Course:     course,
		CourseUser: cu,
		Flash:      flash,
		ActiveTab:  "instructor",
		Data: map[string]any{
			"Run":               run,
			"Heading":           heading,
			"Action":            action,
			"Instructors":       candidates,
			"CurrentInstructor": currentInstructor,
			"ExcludedWeeksText": strings.Join(excludedParts, ","),
			"StudyPrograms":     studyPrograms,
			"CourseLevels":      courseLevels,
		},
	})
}

// CourseRunNewForm shows the create form.
func CourseRunNewForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		course, cu := requireRunManager(w, r, db, slug)
		if course == nil {
			return
		}
		run := &models.CourseRun{Weeks: 12, TestDateCount: 6, Status: "active"}
		renderCourseRunForm(w, r, db, tmpl, course, cu, run,
			"Create course run", "/courses/"+slug+"/instructor/courseruns/new")
	}
}

// CourseRunEditForm shows the edit form.
func CourseRunEditForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		course, cu := requireRunManager(w, r, db, slug)
		if course == nil {
			return
		}
		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		renderCourseRunForm(w, r, db, tmpl, course, cu, run,
			"Edit course run", fmt.Sprintf("/courses/%s/instructor/courseruns/%d/edit", slug, runID))
	}
}

// courseRunFormValues holds the parsed create/edit form.
type courseRunFormValues struct {
	Title         string
	Semester      string
	StudyProgram  string
	CourseLevel   string
	InstructorID  *int64
	Status        string
	StartDate     string
	EndDate       string
	Weeks         int
	ExcludedJSON  string
	TestDateCount int
}

// parseCourseRunForm reads and validates the form. Returns an error message
// (exact UI text) when validation fails.
func parseCourseRunForm(r *http.Request, db *sql.DB) (*courseRunFormValues, string) {
	v := &courseRunFormValues{
		Title:        strings.TrimSpace(r.FormValue("title")),
		Semester:     strings.TrimSpace(r.FormValue("semester")),
		StudyProgram: r.FormValue("study_program"),
		CourseLevel:  r.FormValue("course_level"),
		Status:       r.FormValue("status"),
		StartDate:    r.FormValue("start_date"),
		EndDate:      r.FormValue("end_date"),
	}

	switch v.Status {
	case "active", "completed", "demo":
	default:
		v.Status = "active"
	}

	// A Demo run is exempt from the semester format rule. An empty semester is
	// allowed for any status — it stays a Needs review attribute until set.
	if v.Status != "demo" && v.Semester != "" && !semesterFormat.MatchString(v.Semester) {
		return nil, semesterFormatError
	}

	if !containsString(studyPrograms, v.StudyProgram) {
		v.StudyProgram = ""
	}
	if !containsString(courseLevels, v.CourseLevel) {
		v.CourseLevel = ""
	}

	if instructorStr := r.FormValue("instructor"); instructorStr != "" {
		if id, err := strconv.ParseInt(instructorStr, 10, 64); err == nil {
			var exists int
			db.QueryRow(`SELECT COUNT(*) FROM users WHERE id = ?`, id).Scan(&exists)
			if exists > 0 {
				v.InstructorID = &id
			}
		}
	}

	v.Weeks, _ = strconv.Atoi(r.FormValue("weeks"))
	if v.Weeks < 1 {
		v.Weeks = 12
	}
	v.TestDateCount, _ = strconv.Atoi(r.FormValue("test_date_count"))
	if v.TestDateCount < 1 {
		v.TestDateCount = 6
	}

	var excluded []int
	for _, part := range strings.FieldsFunc(r.FormValue("excluded_weeks"), func(c rune) bool {
		return c == ',' || c == ' ' || c == ';'
	}) {
		if n, err := strconv.Atoi(strings.TrimSpace(part)); err == nil {
			excluded = append(excluded, n)
		}
	}
	data, _ := json.Marshal(models.ExcludedWeeks(excluded))
	v.ExcludedJSON = string(data)

	return v, ""
}

func containsString(list []string, s string) bool {
	for _, item := range list {
		if item == s {
			return true
		}
	}
	return false
}

// CourseRunCreate handles the create form submission.
func CourseRunCreate(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		course, _ := requireRunManager(w, r, db, slug)
		if course == nil {
			return
		}
		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		v, errMsg := parseCourseRunForm(r, db)
		if errMsg != "" {
			SetFlash(w, FlashMessage{Type: "error", Message: errMsg})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new", http.StatusFound)
			return
		}

		var instructorID any
		if v.InstructorID != nil {
			instructorID = *v.InstructorID
		}
		_, err := db.Exec(`
			INSERT INTO course_runs (course_id, title, start_date, end_date, weeks,
			                         excluded_weeks, test_date_count, semester,
			                         study_program, course_level, instructor_id, status)
			VALUES (?, ?, ?, ?, ?, ?, ?, NULLIF(?, ''), NULLIF(?, ''), NULLIF(?, ''), ?, ?)`,
			course.ID, v.Title, v.StartDate, v.EndDate, v.Weeks,
			v.ExcludedJSON, v.TestDateCount, v.Semester,
			v.StudyProgram, v.CourseLevel, instructorID, v.Status)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Error creating course run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
	}
}

// CourseRunUpdate handles the edit form submission.
func CourseRunUpdate(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		course, _ := requireRunManager(w, r, db, slug)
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

		v, errMsg := parseCourseRunForm(r, db)
		if errMsg != "" {
			SetFlash(w, FlashMessage{Type: "error", Message: errMsg})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit", http.StatusFound)
			return
		}

		var instructorID any
		if v.InstructorID != nil {
			instructorID = *v.InstructorID
		}
		_, err := db.Exec(`
			UPDATE course_runs SET title = ?, start_date = ?, end_date = ?, weeks = ?,
			       excluded_weeks = ?, test_date_count = ?, semester = NULLIF(?, ''),
			       study_program = NULLIF(?, ''), course_level = NULLIF(?, ''),
			       instructor_id = ?, status = ?
			WHERE id = ? AND course_id = ?`,
			v.Title, v.StartDate, v.EndDate, v.Weeks,
			v.ExcludedJSON, v.TestDateCount, v.Semester,
			v.StudyProgram, v.CourseLevel, instructorID, v.Status,
			runID, course.ID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Error updating course run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
	}
}

// CourseRunTestDates shows a run's test dates together with the generation form.
func CourseRunTestDates(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireRunViewer(w, r, db, slug)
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
		var testDates []TestDateItem
		tdRows, _ := db.Query(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, runID)
		if tdRows != nil {
			for tdRows.Next() {
				var td TestDateItem
				tdRows.Scan(&td.TestDate.ID, &td.TestDate.CourseRunID, &td.TestDate.ScheduledAt, &td.TestDate.RegistrationDeadline)
				db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ?`, td.TestDate.ID).Scan(&td.RegistrationCount)
				testDates = append(testDates, td)
			}
			tdRows.Close()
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
				"CanManage": canManageRuns(user, cu),
			},
		})
	}
}

// CourseRunSchedule shows the week grid for a course run.
func CourseRunSchedule(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireRunViewer(w, r, db, slug)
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

// participantOverviewLabel maps a RAG status to its badge text and CSS class.
func participantOverviewLabel(status string) (label, class string) {
	switch status {
	case services.ParticipantRed:
		return "At risk", "status-red"
	case services.ParticipantYellow:
		return "Behind", "status-yellow"
	default:
		return "On track", "status-green"
	}
}

// participantStats holds the headline figures the run overview shows for one
// participant; the student detail page shows the same figures.
type participantStats struct {
	CourseRunCount   int
	UnitsDone        int
	TotalUnits       int
	TestsPassed      int
	TotalTests       int
	TestFailures     int
	OpenFailures     string
	DaysSince        string
	RegisteredAhead  bool
	StatusLabel      string
	StatusClass      string
	NextTestID       int64
	NextTestFound    bool
	NextTestFailures int
}

// computeParticipantStats computes one participant's headline figures over
// their whole history in the course, across every run.
func computeParticipantStats(db *sql.DB, pc *services.ProgressCalculator, course *models.Course, userID int64, pace string, now time.Time, berlin *time.Location) participantStats {
	var p participantStats

	// Course runs count: enrollments in this course's runs, Demo runs
	// excluded so the count reads the same on every run's overview.
	db.QueryRow(`
		SELECT COUNT(*) FROM course_run_enrollments e
		JOIN course_runs r ON r.id = e.course_run_id
		WHERE e.user_id = ? AND r.course_id = ? AND r.status != 'demo'`,
		userID, course.ID).Scan(&p.CourseRunCount)

	units, _ := pc.ComputeUnitsWithStatus(userID, pace)
	p.TotalUnits = len(units)
	for _, u := range units {
		if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
			p.UnitsDone++
		}
	}

	tests, _ := pc.ComputeTestsWithStatus(userID, pace)
	p.TotalTests = len(tests)
	for _, t := range tests {
		passed := t.Status == services.StatusPassedOnTime || t.Status == services.StatusPassedLate
		if passed {
			p.TestsPassed++
		} else if !p.NextTestFound {
			p.NextTestID = t.Test.ID
			p.NextTestFound = true
		}
	}

	// Every registration the participant has ever made for this course's
	// tests, across all runs, with sitting outcome and test date.
	failuresByTest := make(map[int64]int)
	var lastAttended *time.Time
	regRows, regErr := db.Query(`
		SELECT tr.test_id, td.scheduled_at, COALESCE(res.attended, 0), res.passed
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		JOIN test_dates td ON td.id = tr.test_date_id
		LEFT JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND t.course_id = ?`, userID, course.ID)
	if regErr == nil {
		for regRows.Next() {
			var testID int64
			var scheduledAt time.Time
			var attended int
			var passed sql.NullBool
			if err := regRows.Scan(&testID, &scheduledAt, &attended, &passed); err != nil {
				continue
			}
			if attended == 1 && passed.Valid && !passed.Bool {
				p.TestFailures++
				failuresByTest[testID]++
			}
			if attended == 1 && (lastAttended == nil || scheduledAt.After(*lastAttended)) {
				at := scheduledAt
				lastAttended = &at
			}
			if scheduledAt.After(now) {
				p.RegisteredAhead = true
			}
		}
		regRows.Close()
	}

	p.OpenFailures = "—"
	if p.NextTestFound {
		p.NextTestFailures = failuresByTest[p.NextTestID]
		p.OpenFailures = strconv.Itoa(p.NextTestFailures)
	}

	p.DaysSince = "—"
	if lastAttended != nil {
		nowB := now.In(berlin)
		lastB := lastAttended.In(berlin)
		nowD := time.Date(nowB.Year(), nowB.Month(), nowB.Day(), 0, 0, 0, 0, berlin)
		lastD := time.Date(lastB.Year(), lastB.Month(), lastB.Day(), 0, 0, 0, 0, berlin)
		p.DaysSince = strconv.Itoa(int(nowD.Sub(lastD).Hours() / 24))
	}

	status, _ := pc.ParticipantStatus(userID, pace)
	p.StatusLabel, p.StatusClass = participantOverviewLabel(status)

	return p
}

// CourseRunOverview shows one run's enrolled participants with progress figures.
func CourseRunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireRunViewer(w, r, db, slug)
		if course == nil {
			return
		}
		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		instructorName := ""
		if run.InstructorID != nil {
			db.QueryRow(`SELECT username FROM users WHERE id = ?`, *run.InstructorID).Scan(&instructorName)
		}

		rows, err := db.Query(`
			SELECT u.id, u.username, u.email, u.first_name, u.last_name,
			       COALESCE(cu2.pace, 'normal')
			FROM course_run_enrollments e
			JOIN users u ON u.id = e.user_id
			LEFT JOIN course_users cu2 ON cu2.user_id = u.id AND cu2.course_id = ?
			WHERE e.course_run_id = ? AND u.is_staff = 0
			ORDER BY u.username`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type OverviewRow struct {
			User models.User
			participantStats
		}

		type TestSummaryRow struct {
			RunningNumber int
			Title         string
			UpNext        int
			Retry         int
		}

		// All tests of the course, in order, for the next-test summary.
		var summary []TestSummaryRow
		summaryIdxByTestID := make(map[int64]int)
		testRows, err := db.Query(`
			SELECT id, running_number, title FROM tests
			WHERE course_id = ? ORDER BY running_number ASC`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		for testRows.Next() {
			var id int64
			var s TestSummaryRow
			if err := testRows.Scan(&id, &s.RunningNumber, &s.Title); err != nil {
				continue
			}
			summaryIdxByTestID[id] = len(summary)
			summary = append(summary, s)
		}
		testRows.Close()

		berlin, _ := time.LoadLocation("Europe/Berlin")
		now := time.Now()

		pc := services.NewProgressCalculator(db, *course)
		var participants []OverviewRow
		for rows.Next() {
			var p OverviewRow
			var pace string
			if err := rows.Scan(&p.User.ID, &p.User.Username, &p.User.Email,
				&p.User.FirstName, &p.User.LastName, &pace); err != nil {
				continue
			}

			p.participantStats = computeParticipantStats(db, pc, course, p.User.ID, pace, now, berlin)

			if p.NextTestFound {
				if idx, ok := summaryIdxByTestID[p.NextTestID]; ok {
					summary[idx].UpNext++
					if p.NextTestFailures > 0 {
						summary[idx].Retry++
					}
				}
			}

			participants = append(participants, p)
		}

		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="course_run_%d_participants.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Username", "Course Runs", "Email", "Units Done", "Total Units",
				"Tests Passed", "Total Tests", "Test Failures", "Open Failures",
				"Days Since Last Attended", "Registered Ahead", "Status"})
			for _, p := range participants {
				registeredAhead := ""
				if p.RegisteredAhead {
					registeredAhead = "yes"
				}
				cw.Write([]string{
					p.User.Username, strconv.Itoa(p.CourseRunCount), p.User.Email,
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.TestsPassed), strconv.Itoa(p.TotalTests),
					strconv.Itoa(p.TestFailures), p.OpenFailures,
					p.DaysSince, registeredAhead, p.StatusLabel,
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
				"InstructorName": instructorName,
				"Participants":   participants,
				"TestSummary":    summary,
			},
		})
	}
}

// CourseRunEnrollments shows a run's roster with enroll/remove controls.
func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireRunViewer(w, r, db, slug)
		if course == nil {
			return
		}
		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		type RunOption struct {
			ID    int64
			Title string
		}
		type EnrolledRow struct {
			UserID      int64
			Username    string
			Email       string
			MoveTargets []RunOption
		}
		var enrolled []EnrolledRow
		rows, err := db.Query(`
			SELECT u.id, u.username, u.email
			FROM course_run_enrollments e
			JOIN users u ON u.id = e.user_id
			WHERE e.course_run_id = ?
			ORDER BY u.username`, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		for rows.Next() {
			var e EnrolledRow
			if err := rows.Scan(&e.UserID, &e.Username, &e.Email); err == nil {
				enrolled = append(enrolled, e)
			}
		}
		rows.Close()

		type CandidateRow struct {
			CourseUserID int64
			Username     string
			Email        string
		}
		var candidates []CandidateRow
		rows, err = db.Query(`
			SELECT cu2.id, u.username, u.email
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.course_id = ? AND cu2.is_participant = 1
			  AND NOT EXISTS (SELECT 1 FROM course_run_enrollments e
			                  WHERE e.course_run_id = ? AND e.user_id = cu2.user_id)
			ORDER BY u.username`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		for rows.Next() {
			var c CandidateRow
			if err := rows.Scan(&c.CourseUserID, &c.Username, &c.Email); err == nil {
				candidates = append(candidates, c)
			}
		}
		rows.Close()

		// Move destinations: for each enrolled participant, the course's other
		// runs they are not already enrolled in.
		var allRuns []RunOption
		rows, err = db.Query(`SELECT id, title FROM course_runs WHERE course_id = ? ORDER BY title ASC`, course.ID)
		if err == nil {
			for rows.Next() {
				var ro RunOption
				if err := rows.Scan(&ro.ID, &ro.Title); err == nil {
					allRuns = append(allRuns, ro)
				}
			}
			rows.Close()
		}
		heldRuns := make(map[int64]map[int64]bool)
		rows, err = db.Query(`
			SELECT e.user_id, e.course_run_id
			FROM course_run_enrollments e
			JOIN course_runs r ON r.id = e.course_run_id
			WHERE r.course_id = ?`, course.ID)
		if err == nil {
			for rows.Next() {
				var uid, rid int64
				if err := rows.Scan(&uid, &rid); err == nil {
					if heldRuns[uid] == nil {
						heldRuns[uid] = make(map[int64]bool)
					}
					heldRuns[uid][rid] = true
				}
			}
			rows.Close()
		}
		for i := range enrolled {
			for _, ro := range allRuns {
				if !heldRuns[enrolled[i].UserID][ro.ID] {
					enrolled[i].MoveTargets = append(enrolled[i].MoveTargets, ro)
				}
			}
		}

		tmpl.Render(w, "courses/course_run_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":        run,
				"Enrolled":   enrolled,
				"Candidates": candidates,
				"CanManage":  canManageRuns(user, cu),
			},
		})
	}
}

// CourseRunEnrollPost enrolls a course participant in a run.
func CourseRunEnrollPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course := requireEnrollmentManager(w, r, db, slug, runIDStr)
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

		enrollmentsURL := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/enrollments"

		courseUserID, _ := strconv.ParseInt(r.FormValue("course_user_id"), 10, 64)
		var targetUserID int64
		var username string
		err = db.QueryRow(`
			SELECT u.id, u.username
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.id = ? AND cu2.course_id = ?`, courseUserID, course.ID).
			Scan(&targetUserID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, enrollmentsURL, http.StatusFound)
			return
		}

		var seq int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments
			WHERE user_id = ? AND course_run_id IN (SELECT id FROM course_runs WHERE course_id = ?)`,
			targetUserID, course.ID).Scan(&seq)

		_, err = db.Exec(`
			INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id, sequence)
			VALUES (?, ?, ?)`, targetUserID, runID, seq+1)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll participant."})
			http.Redirect(w, r, enrollmentsURL, http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success",
			Message: fmt.Sprintf("Enrolled %s in %s.", username, run.Title)})
		http.Redirect(w, r, enrollmentsURL, http.StatusFound)
	}
}

// CourseRunEnrollmentRemove removes a participant from a run.
func CourseRunEnrollmentRemove(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		targetUserID, _ := strconv.ParseInt(r.PathValue("uid"), 10, 64)

		course := requireEnrollmentManager(w, r, db, slug, runIDStr)
		if course == nil {
			return
		}
		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		enrollmentsURL := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/enrollments"

		var username string
		err = db.QueryRow(`
			SELECT u.username FROM course_run_enrollments e
			JOIN users u ON u.id = e.user_id
			WHERE e.course_run_id = ? AND e.user_id = ?`, runID, targetUserID).Scan(&username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Enrollment not found."})
			http.Redirect(w, r, enrollmentsURL, http.StatusFound)
			return
		}

		db.Exec(`DELETE FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`,
			runID, targetUserID)

		SetFlash(w, FlashMessage{Type: "success",
			Message: fmt.Sprintf("Removed %s from %s.", username, run.Title)})
		http.Redirect(w, r, enrollmentsURL, http.StatusFound)
	}
}

// CourseRunEnrollmentMove moves a participant from this run to another run of
// the course. Test registrations and results are untouched, so progress —
// aggregated by test number across runs — is preserved.
func CourseRunEnrollmentMove(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		targetUserID, _ := strconv.ParseInt(r.PathValue("uid"), 10, 64)

		course := requireEnrollmentManager(w, r, db, slug, runIDStr)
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

		enrollmentsURL := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/enrollments"

		var username string
		var sequence int
		err := db.QueryRow(`
			SELECT u.username, e.sequence FROM course_run_enrollments e
			JOIN users u ON u.id = e.user_id
			WHERE e.course_run_id = ? AND e.user_id = ?`, runID, targetUserID).
			Scan(&username, &sequence)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Enrollment not found."})
			http.Redirect(w, r, enrollmentsURL, http.StatusFound)
			return
		}

		targetRunID, _ := strconv.ParseInt(r.FormValue("target_run_id"), 10, 64)
		targetRun, err := loadCourseRun(db, targetRunID, course.ID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Target run not found."})
			http.Redirect(w, r, enrollmentsURL, http.StatusFound)
			return
		}

		var alreadyEnrolled int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`,
			targetRunID, targetUserID).Scan(&alreadyEnrolled)
		if targetRunID == runID || alreadyEnrolled > 0 {
			SetFlash(w, FlashMessage{Type: "error",
				Message: fmt.Sprintf("%s is already enrolled in %s.", username, targetRun.Title)})
			http.Redirect(w, r, enrollmentsURL, http.StatusFound)
			return
		}

		tx, err := db.Begin()
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not move participant."})
			http.Redirect(w, r, enrollmentsURL, http.StatusFound)
			return
		}
		_, err = tx.Exec(`DELETE FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`,
			runID, targetUserID)
		if err == nil {
			_, err = tx.Exec(`INSERT INTO course_run_enrollments (user_id, course_run_id, sequence) VALUES (?, ?, ?)`,
				targetUserID, targetRunID, sequence)
		}
		if err != nil {
			tx.Rollback()
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not move participant."})
			http.Redirect(w, r, enrollmentsURL, http.StatusFound)
			return
		}
		tx.Commit()

		SetFlash(w, FlashMessage{Type: "success",
			Message: fmt.Sprintf("Moved %s to %s.", username, targetRun.Title)})
		http.Redirect(w, r, enrollmentsURL, http.StatusFound)
	}
}

// CreateTestDatesPost generates test dates for a run.
func CreateTestDatesPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, _ := requireRunManager(w, r, db, slug)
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

		testDatesURL := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/testdates"

		firstDateStr := r.FormValue("first_date")
		firstTimeStr := r.FormValue("first_time")
		intervalWeeksStr := r.FormValue("interval")
		numberOfTestsStr := r.FormValue("number_of_tests")
		skipDatesStr := r.FormValue("skip_dates") // comma-separated dates
		removeExisting := r.FormValue("remove_existing") == "1"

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
