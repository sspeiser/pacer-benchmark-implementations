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

	"pacer/models"
	"pacer/services"
)

// semesterRe is the required format for a non-Demo run's semester:
// a four-digit year, a hyphen, then uppercase SS or WS.
var semesterRe = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

var dateRe = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}$`)

const msgSemesterFormat = "Semester must look like 2026-WS or 2026-SS."

// RunListItem is one row of the course-run list.
type RunListItem struct {
	Run            models.CourseRun
	InstructorName string
	TestDateCount  int
	Enrolled       int
}

// CourseRunList shows every run of the course in one table, with a status
// filter and a scope (my runs / all runs). Default shows every run.
func CourseRunList(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		where := []string{"cr.course_id = ?"}
		args := []any{course.ID}

		statusFilter := strings.ToLower(r.URL.Query().Get("status"))
		switch statusFilter {
		case "active", "completed", "demo":
			where = append(where, "UPPER(cr.status) = ?")
			args = append(args, strings.ToUpper(statusFilter))
		default:
			statusFilter = "all"
		}

		scopeFilter := strings.ToLower(r.URL.Query().Get("scope"))
		if scopeFilter == "my" {
			where = append(where, "cr.instructor_id = ?")
			args = append(args, user.ID)
		} else {
			scopeFilter = "all"
		}

		rows, err := db.Query(`
			SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date,
			       cr.weeks, cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
			       cr.semester, cr.study_program, cr.course_level, cr.instructor_id, cr.status,
			       u.username,
			       (SELECT COUNT(*) FROM test_dates td WHERE td.course_run_id = cr.id),
			       (SELECT COUNT(*) FROM course_run_enrollments cre WHERE cre.course_run_id = cr.id)
			FROM course_runs cr
			LEFT JOIN users u ON u.id = cr.instructor_id
			WHERE ` + strings.Join(where, " AND ") + `
			ORDER BY
				(cr.semester IS NOT NULL AND cr.semester <> '') DESC, cr.semester DESC,
				(cr.study_program IS NOT NULL AND cr.study_program <> '') DESC, cr.study_program ASC,
				(cr.course_level IS NOT NULL AND cr.course_level <> '') DESC, cr.course_level ASC,
				cr.id ASC`, args...)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var items []RunListItem
		for rows.Next() {
			var item RunListItem
			var excludedJSON string
			var instructorName sql.NullString
			if err := rows.Scan(
				&item.Run.ID, &item.Run.CourseID, &item.Run.Title, &item.Run.StartDate, &item.Run.EndDate,
				&item.Run.Weeks, &excludedJSON, &item.Run.TestDateCount, &item.Run.EnrollmentOpen,
				&item.Run.Semester, &item.Run.StudyProgram, &item.Run.CourseLevel, &item.Run.InstructorID, &item.Run.Status,
				&instructorName, &item.TestDateCount, &item.Enrolled,
			); err != nil {
				continue
			}
			json.Unmarshal([]byte(excludedJSON), &item.Run.ExcludedWeeks)
			item.InstructorName = instructorName.String
			items = append(items, item)
		}

		tmpl.Render(w, "courses/course_run_list.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Runs":         items,
				"StatusFilter": statusFilter,
				"ScopeFilter":  scopeFilter,
			},
		})
	}
}

type instructorCandidate struct {
	ID       int64
	Username string
	Email    string
}

// mergeMaps overlays b on top of a (b wins) and returns the result.
func mergeMaps(a, b map[string]any) map[string]any {
	out := make(map[string]any, len(a)+len(b))
	for k, v := range a {
		out[k] = v
	}
	for k, v := range b {
		out[k] = v
	}
	return out
}

// instructorCandidates returns every staff user of the application together
// with every instructor of the course (deduplicated), sorted by username.
func instructorCandidates(db *sql.DB, courseID int64) []instructorCandidate {
	rows, err := db.Query(`
		SELECT u.id, u.username, u.email
		FROM users u
		WHERE u.is_active = 1 AND (
			u.is_staff = 1
			OR u.id IN (SELECT cu.user_id FROM course_users cu WHERE cu.course_id = ? AND cu.is_instructor = 1)
		)
		ORDER BY (CASE WHEN u.username = '' THEN 1 ELSE 0 END), u.username ASC`, courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	seen := make(map[int64]bool)
	var candidates []instructorCandidate
	for rows.Next() {
		var c instructorCandidate
		if err := rows.Scan(&c.ID, &c.Username, &c.Email); err != nil {
			continue
		}
		if seen[c.ID] {
			continue
		}
		seen[c.ID] = true
		candidates = append(candidates, c)
	}
	sort.Slice(candidates, func(i, j int) bool { return candidates[i].ID < candidates[j].ID })
	return candidates
}

// runFormModel is the shape rendered by the create/edit form.
func runFormModel(run *models.CourseRun, candidates []instructorCandidate) map[string]any {
	data := map[string]any{
		"Run":              run,
		"Instructors":      candidates,
		"FormStatus":       strings.ToLower(run.Status),
		"ExcludedWeeksStr": strings.Trim(strings.Join(mapSlice(run.ExcludedWeeks, func(i int) string { return strconv.Itoa(i) }), ", "), ", "),
	}
	if data["FormStatus"] == "" {
		data["FormStatus"] = "active"
	}
	return data
}

func mapSlice[T any](s []T, f func(T) string) []string {
	out := make([]string, 0, len(s))
	for _, v := range s {
		out = append(out, f(v))
	}
	return out
}

// loadRunForCourse loads a run and verifies it belongs to the course.
func loadRunForCourse(db *sql.DB, runID, courseID int64) (*models.CourseRun, bool) {
	var run models.CourseRun
	var excludedJSON string
	err := db.QueryRow(`
		SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks,
		       test_date_count, enrollment_open, semester, study_program, course_level,
		       instructor_id, status
		FROM course_runs WHERE id = ? AND course_id = ?`, runID, courseID).Scan(
		&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.EndDate,
		&run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
		&run.Semester, &run.StudyProgram, &run.CourseLevel, &run.InstructorID, &run.Status,
	)
	if err != nil {
		return nil, false
	}
	json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
	return &run, true
}

// CourseRunCreateForm shows the create form.
func CourseRunCreateForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run := &models.CourseRun{
			CourseID:      course.ID,
			Status:        "ACTIVE",
			Weeks:         12,
			TestDateCount: 6,
		}

		tmpl.Render(w, "courses/course_run_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: mergeMaps(map[string]any{"Heading": "Create course run", "FormAction": "/courses/" + slug + "/instructor/courseruns/new/"},
				runFormModel(run, instructorCandidates(db, course.ID))),
		})
	}
}

// CourseRunUpdateForm shows the edit form.
func CourseRunUpdateForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, ok := loadRunForCourse(db, runID, course.ID)
		if !ok {
			http.NotFound(w, r)
			return
		}

		candidates := instructorCandidates(db, course.ID)
		if run.InstructorID != nil {
			// The currently assigned instructor is always among the options.
			var already bool
			for _, c := range candidates {
				if c.ID == *run.InstructorID {
					already = true
				}
			}
			if !already {
				var c instructorCandidate
				db.QueryRow(`SELECT id, username, email FROM users WHERE id = ?`, *run.InstructorID).Scan(&c.ID, &c.Username, &c.Email)
				candidates = append(candidates, c)
			}
		}

		tmpl.Render(w, "courses/course_run_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: mergeMaps(map[string]any{"Heading": "Edit course run", "FormAction": "/courses/" + slug + "/instructor/courseruns/" + r.PathValue("id") + "/edit/"},
				runFormModel(run, candidates)),
		})
	}
}

// parseRunForm reads and validates the create/edit form fields.
// Returns the parsed values and a list of error messages (empty when valid).
func parseRunForm(r *http.Request) (*models.CourseRun, []string) {
	run := &models.CourseRun{}
	var errs []string

	if strings.TrimSpace(r.FormValue("title")) == "" {
		errs = append(errs, "Title is required.")
	}
	run.Title = strings.TrimSpace(r.FormValue("title"))

	status := strings.ToLower(strings.TrimSpace(r.FormValue("status")))
	if status == "" {
		status = "active"
	}
	switch status {
	case "active", "completed", "demo":
		run.Status = strings.ToUpper(status)
	default:
		errs = append(errs, "Status must be one of Active, Completed or Demo.")
	}

	// Semester: a non-Demo run's semester, when one is given, must match
	// ^\d{4}-(SS|WS)$; a run without one is simply needs-review. Demo runs
	// accept any semester or none at all.
	semester := strings.TrimSpace(r.FormValue("semester"))
	if semester != "" && run.Status != "DEMO" && !semesterRe.MatchString(semester) {
		errs = append(errs, msgSemesterFormat)
	}
	if semester != "" {
		run.Semester = &semester
	}

	studyProgram := strings.TrimSpace(r.FormValue("study_program"))
	if studyProgram != "" {
		run.StudyProgram = &studyProgram
	}

	courseLevel := strings.TrimSpace(r.FormValue("course_level"))
	if courseLevel != "" {
		run.CourseLevel = &courseLevel
	}

	instructorIDStr := strings.TrimSpace(r.FormValue("instructor"))
	if instructorIDStr != "" {
		instructorID, err := strconv.ParseInt(instructorIDStr, 10, 64)
		if err != nil || instructorID <= 0 {
			errs = append(errs, "Invalid instructor.")
		} else {
			run.InstructorID = &instructorID
		}
	}

	if !dateRe.MatchString(r.FormValue("start_date")) {
		errs = append(errs, "Start date is required.")
	}
	run.StartDate = strings.TrimSpace(r.FormValue("start_date"))

	if !dateRe.MatchString(r.FormValue("end_date")) {
		errs = append(errs, "End date is required.")
	}
	run.EndDate = strings.TrimSpace(r.FormValue("end_date"))

	if weeks, err := strconv.Atoi(strings.TrimSpace(r.FormValue("weeks"))); err == nil && weeks > 0 {
		run.Weeks = weeks
	} else {
		run.Weeks = 12
	}

	if count, err := strconv.Atoi(strings.TrimSpace(r.FormValue("test_date_count"))); err == nil && count >= 0 {
		run.TestDateCount = count
	} else {
		run.TestDateCount = 6
	}

	var excluded []int
	if raw := strings.TrimSpace(r.FormValue("excluded_weeks")); raw != "" {
		for _, part := range strings.FieldsFunc(raw, func(r rune) bool { return r == ',' || r == ';' }) {
			if n, err := strconv.Atoi(strings.TrimSpace(part)); err == nil && n > 0 {
				excluded = append(excluded, n)
			}
		}
	}
	run.ExcludedWeeks = models.ExcludedWeeks(excluded)

	return run, errs
}

// rerenderRunForm re-renders the create/edit form with the submitted values
// and the accumulated error messages.
func rerenderRunForm(db *sql.DB, tmpl TemplateRenderer, w http.ResponseWriter, r *http.Request,
	course *models.Course, cu *models.CourseUser, heading, formAction string, run *models.CourseRun, errs []string) {
	user := MustGetUser(r)
	candidates := instructorCandidates(db, course.ID)
	if run.InstructorID != nil {
		// The currently assigned instructor is always among the options.
		var already bool
		for _, c := range candidates {
			if c.ID == *run.InstructorID {
				already = true
			}
		}
		if !already {
			var c instructorCandidate
			db.QueryRow(`SELECT id, username, email FROM users WHERE id = ?`, *run.InstructorID).Scan(&c.ID, &c.Username, &c.Email)
			candidates = append(candidates, c)
		}
	}

	tmpl.Render(w, "courses/course_run_form.html", PageData{
		User:       user,
		Course:     course,
		CourseUser: cu,
		ActiveTab:  "instructor",
		Data: mergeMaps(map[string]any{"Heading": heading, "FormAction": formAction, "Errors": errs},
			runFormModel(run, candidates)),
	})
}

// CourseRunCreatePost creates a run.
func CourseRunCreatePost(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, errs := parseRunForm(r)
		if len(errs) > 0 {
			rerenderRunForm(db, tmpl, w, r, course, cu, "Create course run",
				"/courses/"+slug+"/instructor/courseruns/new/", run, errs)
			return
		}

		run.CourseID = course.ID
		excludedJSON, _ := json.Marshal(run.ExcludedWeeks)

		res, err := db.Exec(`
			INSERT INTO course_runs (course_id, title, start_date, end_date, weeks, excluded_weeks, test_date_count,
			                        semester, study_program, course_level, instructor_id, status)
			VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
			course.ID, run.Title, run.StartDate, run.EndDate, run.Weeks, string(excludedJSON), run.TestDateCount,
			run.Semester, run.StudyProgram, run.CourseLevel, run.InstructorID, run.Status)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		_ = res
		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusSeeOther)
	}
}

// CourseRunUpdatePost updates a run.
func CourseRunUpdatePost(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		idPath := r.PathValue("id")

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if _, ok := loadRunForCourse(db, runID, course.ID); !ok {
			http.NotFound(w, r)
			return
		}

		run, errs := parseRunForm(r)
		if len(errs) > 0 {
			rerenderRunForm(db, tmpl, w, r, course, cu, "Edit course run",
				"/courses/"+slug+"/instructor/courseruns/"+idPath+"/edit/", run, errs)
			return
		}

		excludedJSON, _ := json.Marshal(run.ExcludedWeeks)

		res, err := db.Exec(`
			UPDATE course_runs
			SET title = ?, semester = ?, study_program = ?, course_level = ?, instructor_id = ?,
			    status = ?, start_date = ?, end_date = ?, weeks = ?, excluded_weeks = ?, test_date_count = ?
			WHERE id = ? AND course_id = ?`,
			run.Title, run.Semester, run.StudyProgram, run.CourseLevel, run.InstructorID,
			run.Status, run.StartDate, run.EndDate, run.Weeks, string(excludedJSON), run.TestDateCount,
			runID, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		if n, _ := res.RowsAffected(); n == 0 {
			http.NotFound(w, r)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusSeeOther)
	}
}

// CourseRunTestDates shows a run's test dates with actions to record
// results, export registrations and create new test dates.
func CourseRunTestDates(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, ok := loadRunForCourse(db, runID, course.ID)
		if !ok {
			http.NotFound(w, r)
			return
		}

		type TestDateItem struct {
			TestDate          models.TestDate
			RegistrationCount int
		}

		tdRows, err := db.Query(`
			SELECT td.id, td.scheduled_at, td.registration_deadline,
			       (SELECT COUNT(*) FROM test_registrations tr WHERE tr.test_date_id = td.id)
			FROM test_dates td
			WHERE td.course_run_id = ?
			ORDER BY td.scheduled_at ASC`, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer tdRows.Close()

		var dates []TestDateItem
		for tdRows.Next() {
			var item TestDateItem
			if err := tdRows.Scan(&item.TestDate.ID, &item.TestDate.ScheduledAt,
				&item.TestDate.RegistrationDeadline, &item.RegistrationCount); err != nil {
				continue
			}
			item.TestDate.CourseRunID = runID
			dates = append(dates, item)
		}

		tmpl.Render(w, "courses/course_run_testdates.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":   run,
				"Dates": dates,
			},
		})
	}
}

// CourseRunOverviewParticipant is one row of a run's overview table.
type CourseRunOverviewParticipant struct {
	UserID      int64
	Username    string
	Email       string
	Name        string
	Pace        string
	UnitsDone   int
	TotalUnits  int
	TestsDone   int
	TotalTests  int
	FailedTests int
	NextUnit    string
	NextTest    string
	Status      string
	StatusLabel string
	StatusClass string
}

func participantStatusBadge(status string) (label, class string) {
	switch status {
	case services.ParticipantYellow:
		return "Behind", "status-yellow"
	case services.ParticipantRed:
		return "At risk", "status-red"
	default:
		return "On track", "status-green"
	}
}

// CourseRunOverview shows a run's enrolled participants with per-run
// progress figures, plus links to its schedule, test dates and enrollments.
func CourseRunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, ok := loadRunForCourse(db, runID, course.ID)
		if !ok {
			http.NotFound(w, r)
			return
		}

		instructorName := ""
		if run.InstructorID != nil {
			db.QueryRow(`SELECT COALESCE(NULLIF(TRIM(username), ''), email) FROM users WHERE id = ?`,
				*run.InstructorID).Scan(&instructorName)
		}

		rows, err := db.Query(`
			SELECT u.id, u.username, u.email,
			       COALESCE(NULLIF(TRIM(u.first_name || ' ' || u.last_name), ''), u.username),
			       COALESCE(cu.pace, 'normal')
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			LEFT JOIN course_users cu ON cu.user_id = u.id AND cu.course_id = ?
			WHERE cre.course_run_id = ?
			ORDER BY u.last_name, u.first_name, u.username, u.email`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		pc := services.NewProgressCalculator(db, *course)
		overview := map[int64]*CourseRunOverviewParticipant{}
		var participantIDs []int64
		for rows.Next() {
			var p CourseRunOverviewParticipant
			if err := rows.Scan(&p.UserID, &p.Username, &p.Email, &p.Name, &p.Pace); err != nil {
				continue
			}
			overview[p.UserID] = &p
			participantIDs = append(participantIDs, p.UserID)
		}

		for id := range overview {
			p := overview[id]
			units, err := pc.UnitStatusesForRun(id, *run, p.Pace)
			if err != nil {
				units = nil
			}
			tests, err := pc.TestStatusesForRun(id, *run, p.Pace)
			if err != nil {
				tests = nil
			}

			p.TotalUnits = len(units)
			for _, u := range units {
				if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
					p.UnitsDone++
				}
			}
			p.TotalTests = len(tests)
			for _, t := range tests {
				switch t.Status {
				case services.StatusPassedOnTime, services.StatusPassedLate:
					p.TestsDone++
				case services.StatusFailed:
					p.FailedTests++
				}
			}

			if p.NextUnit == "" {
				for _, u := range units {
					if u.Progress == nil || u.Progress.FinishedAt == nil {
						p.NextUnit = fmt.Sprintf("%d · %s", u.Unit.RunningNumber, u.Unit.Title)
						break
					}
				}
			}
			if p.NextTest == "" {
				for _, t := range tests {
					if t.Result == nil || t.Result.Passed == nil || !*t.Result.Passed {
						p.NextTest = fmt.Sprintf("%d · %s", t.Test.RunningNumber, t.Test.Title)
						break
					}
				}
			}

			status, err := pc.ParticipantStatusForRun(id, *run, p.Pace)
			if err != nil {
				status = services.ParticipantGreen
			}
			p.Status = status
			p.StatusLabel, p.StatusClass = participantStatusBadge(status)
		}

		participants := make([]CourseRunOverviewParticipant, 0, len(participantIDs))
		for _, id := range participantIDs {
			participants = append(participants, *overview[id])
		}

		// CSV export
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="course_run_%d_participants.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Email", "Name", "Pace", "Units Done", "Total Units", "Tests Passed", "Total Tests", "Failed", "Next Unit", "Next Test", "Status"})
			for _, p := range participants {
				cw.Write([]string{
					p.Email, p.Name, p.Pace,
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.TestsDone), strconv.Itoa(p.TotalTests),
					strconv.Itoa(p.FailedTests),
					p.NextUnit, p.NextTest, p.StatusLabel,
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
			},
		})
	}
}

// EnrolledParticipant is a row of the run's enrollments list.
type EnrolledParticipant struct {
	EnrollmentID int64
	UserID       int64
	Username     string
	Email        string
}

// EnrollCandidate is one option of the "enroll participant" select.
type EnrollCandidate struct {
	CourseUserID int64
	Username     string
	Email        string
	OptionText   string
}

// CourseRunEnrollments lists a run's enrolled participants and offers a
// select to enroll a course participant who is not yet in this run.
func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, ok := loadRunForCourse(db, runID, course.ID)
		if !ok {
			http.NotFound(w, r)
			return
		}

		enrolledRows, err := db.Query(`
			SELECT cre.id, u.id, u.username, u.email
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.course_run_id = ?
			ORDER BY u.last_name, u.first_name, u.username, u.email`, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer enrolledRows.Close()

		var enrolled []EnrolledParticipant
		for enrolledRows.Next() {
			var e EnrolledParticipant
			if err := enrolledRows.Scan(&e.EnrollmentID, &e.UserID, &e.Username, &e.Email); err != nil {
				continue
			}
			enrolled = append(enrolled, e)
		}

		candRows, err := db.Query(`
			SELECT cu.id, u.username, u.email
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.is_participant = 1
			  AND NOT EXISTS (
			      SELECT 1 FROM course_run_enrollments cre
			      WHERE cre.user_id = cu.user_id AND cre.course_run_id = ?
			  )
			ORDER BY u.last_name, u.first_name, u.username`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer candRows.Close()

		var candidates []EnrollCandidate
		for candRows.Next() {
			var c EnrollCandidate
			if err := candRows.Scan(&c.CourseUserID, &c.Username, &c.Email); err != nil {
				continue
			}
			c.OptionText = fmt.Sprintf("%s (%s)", c.Username, c.Email)
			candidates = append(candidates, c)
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
			},
		})
	}
}

// CourseRunEnrollPost enrolls a course participant in the run.
func CourseRunEnrollPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		back := "/courses/" + slug + "/instructor/courseruns/" + r.PathValue("id") + "/enrollments"

		run, ok := loadRunForCourse(db, runID, course.ID)
		if !ok {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		targetID, err := strconv.ParseInt(strings.TrimSpace(r.FormValue("course_user_id")), 10, 64)
		if err != nil || targetID <= 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Select a participant to enroll."})
			http.Redirect(w, r, back, http.StatusFound)
			return
		}

		// The select's value is the course-user id; resolve the participant from it.
		var enrollUserID int64
		if err := db.QueryRow(`SELECT user_id FROM course_users WHERE id = ? AND course_id = ? AND is_participant = 1`,
			targetID, course.ID).Scan(&enrollUserID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, back, http.StatusFound)
			return
		}

		var already int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			enrollUserID, runID).Scan(&already)
		if already > 0 {
			var username string
			db.QueryRow(`SELECT username FROM users WHERE id = ?`, enrollUserID).Scan(&username)
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already in %s.", username, run.Title)})
			http.Redirect(w, r, back, http.StatusFound)
			return
		}

		var seq int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id IN (SELECT id FROM course_runs WHERE course_id = ?)`,
			enrollUserID, course.ID).Scan(&seq)

		_, err = db.Exec(`
			INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id, sequence)
			VALUES (?, ?, ?)`, enrollUserID, runID, seq+1)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll participant."})
			http.Redirect(w, r, back, http.StatusFound)
			return
		}

		var username string
		db.QueryRow(`SELECT username FROM users WHERE id = ?`, enrollUserID).Scan(&username)
		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, run.Title)})
		http.Redirect(w, r, back, http.StatusFound)
	}
}

// CourseRunUnenrollPost removes a participant from the run.
func CourseRunUnenrollPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		enrollmentID, _ := strconv.ParseInt(r.PathValue("enrollmentID"), 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		back := "/courses/" + slug + "/instructor/courseruns/" + r.PathValue("id") + "/enrollments"

		var courseRunID int64
		var username string
		err := db.QueryRow(`
			SELECT cre.course_run_id, u.username
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.id = ?`, enrollmentID).Scan(&courseRunID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Enrollment not found."})
			http.Redirect(w, r, back, http.StatusFound)
			return
		}

		run, ok := loadRunForCourse(db, courseRunID, course.ID)
		if !ok {
			http.NotFound(w, r)
			return
		}

		if _, err := db.Exec(`DELETE FROM course_run_enrollments WHERE id = ?`, enrollmentID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not remove participant."})
			http.Redirect(w, r, back, http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, run.Title)})
		http.Redirect(w, r, back, http.StatusFound)
	}
}
