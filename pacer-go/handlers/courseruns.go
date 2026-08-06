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

var semesterRegex = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

type StatusOption struct {
	Value string
	Label string
}

var statusOptions = []StatusOption{
	{Value: "", Label: "All"},
	{Value: "active", Label: "Active"},
	{Value: "completed", Label: "Completed"},
	{Value: "demo", Label: "Demo"},
}

// ManageCourseRuns shows the course runs list with filtering and sorting.
func ManageCourseRuns(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Parse filters
		statusFilter := r.URL.Query().Get("status")
		scope := r.URL.Query().Get("scope")

		var whereClauses []string
		var args []any

		whereClauses = append(whereClauses, "cr.course_id = ?")
		args = append(args, course.ID)

		if statusFilter != "" && statusFilter != "all" {
			whereClauses = append(whereClauses, "cr.status = ?")
			args = append(args, statusFilter)
		}

		if scope == "my_runs" {
			// Show runs assigned to the current user or where the user is an instructor (course users)
			whereClauses = append(whereClauses, `(cr.instructor_id = ? OR cr.course_id IN (SELECT course_id FROM course_users WHERE user_id = ? AND is_instructor = 1))`)
			args = append(args, user.ID, user.ID)
		}

		var whereSQL string
		if len(whereClauses) > 0 {
			whereSQL = "WHERE " + strings.Join(whereClauses, " AND ")
		}

		// Sort: semester DESC (NULLs last), study_program ASC, course_level ASC
		sortSQL := `
			ORDER BY 
				CASE WHEN cr.semester IS NULL THEN 1 ELSE 0 END ASC,
				cr.semester DESC COLLATE BINARY,
				COALESCE(cr.study_program, '~') ASC,
				COALESCE(cr.course_level, '~') ASC
		`

		query := `
			SELECT cr.id, cr.course_id, cr.title, cr.semester, cr.study_program, cr.course_level,
			       cr.instructor_id, cr.status, cr.start_date, cr.end_date, cr.weeks, cr.excluded_weeks,
			       cr.test_date_count, cr.enrollment_open
			FROM course_runs cr
		` + whereSQL + sortSQL

		rows, err := db.Query(query, args...)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type RunItem struct {
			Run             models.CourseRun
			EnrollmentCount int
			TestDateCount   int
			InstructorName  string
		}
		var runItems []RunItem

		for rows.Next() {
			item := RunItem{}
			var excludedJSON string
			if err := rows.Scan(
				&item.Run.ID, &item.Run.CourseID, &item.Run.Title,
				&item.Run.Semester, &item.Run.StudyProgram, &item.Run.CourseLevel,
				&item.Run.InstructorID, &item.Run.Status, &item.Run.StartDate, &item.Run.EndDate,
				&item.Run.Weeks, &excludedJSON, &item.Run.TestDateCount, &item.Run.EnrollmentOpen,
			); err != nil {
				continue
			}
			json.Unmarshal([]byte(excludedJSON), &item.Run.ExcludedWeeks)

			// Count enrollments
			db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ?`, item.Run.ID).Scan(&item.EnrollmentCount)

			// Count test dates
			db.QueryRow(`SELECT COUNT(*) FROM test_dates WHERE course_run_id = ?`, item.Run.ID).Scan(&item.TestDateCount)

			// Load instructor name
			if item.Run.InstructorID.Valid {
				var username, fName, lName string
				err := db.QueryRow(`SELECT username, first_name, last_name FROM users WHERE id = ?`, item.Run.InstructorID.Int64).Scan(&username, &fName, &lName)
				if err == nil && (fName != "" || lName != "") {
					item.InstructorName = fName + " " + lName
				} else if err == nil {
					item.InstructorName = username
				}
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
				"CourseRuns":    runItems,
				"StatusFilter": statusFilter,
				"Scope":        scope,
				"StatusOptions": statusOptions,
			},
		})
	}
}

// CreateCourseRunForm shows the new course run creation form.
func CreateCourseRunForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		instructors := getInstructorOptions(db, course.ID, user.ID)

		tmpl.Render(w, "courses/courserun_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      ConsumeFlash(w, r),
			ActiveTab:  "instructor",
			Data: map[string]any{
				"EditPage":    false,
				"Run":         &models.CourseRun{},
				"Instructors": instructors,
				"SemesterRegex": `^\d{4}-(SS|WS)$`,
			},
		})
	}
}

// CreateCourseRunPost handles course run creation.
func CreateCourseRunPost(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		user := MustGetUser(r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		title := strings.TrimSpace(r.FormValue("title"))
		semesterStr := strings.TrimSpace(r.FormValue("semester"))
		studyProgram := r.FormValue("study_program")
		courseLevel := r.FormValue("course_level")
		instructorIDStr := r.FormValue("instructor")
		status := r.FormValue("status")
		startDate := r.FormValue("start_date")
		endDate := r.FormValue("end_date")
		weeksStr := r.FormValue("weeks")
		excludedWeeksStr := r.FormValue("excluded_weeks")
		testDateCountStr := r.FormValue("test_date_count")

		// Default values
		if status == "" {
			status = "active"
		}
		weeks, _ := strconv.Atoi(weeksStr)
		if weeks <= 0 {
			weeks = 12
		}
		testDateCount, _ := strconv.Atoi(testDateCountStr)
		if testDateCount <= 0 {
			testDateCount = 6
		}

		// Parse instructor ID
		var instructorID sql.NullInt64
		if instructorIDStr != "" && instructorIDStr != "0" {
			id, _ := strconv.ParseInt(instructorIDStr, 10, 64)
			if id > 0 {
				instructorID = sql.NullInt64{Int64: id, Valid: true}
			}
		}

		// Parse semester
		var semester *string
		if semesterStr != "" {
			s := semesterStr
			semester = &s
		}

		// Validate study program
		if studyProgram != "" && studyProgram != "BIF" && studyProgram != "BWI" {
			studyProgram = ""
		}

		// Parse study program and course level
		var sp, cl *string
		if studyProgram != "" {
			studyProgram = strings.ToUpper(studyProgram)
			if studyProgram == "BIF" || studyProgram == "BWI" {
				sp = &studyProgram
			}
		}
		if courseLevel != "" {
			courseLevel = strings.ToUpper(courseLevel)
			if courseLevel == "PRO-1" || courseLevel == "PRO-2" {
				cl = &courseLevel
			}
		}

		// Validate semester format (unless status is Demo)
		if semester != nil && *semester != "" && status != "demo" {
			if !semesterRegex.MatchString(*semester) {
				instructors := getInstructorOptions(db, course.ID, user.ID)
				tmpl.Render(w, "courses/courserun_form.html", PageData{
					User:       user,
					Course:     course,
					CourseUser: cu,
					Flash:      []FlashMessage{{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."}},
					ActiveTab:  "instructor",
					Data: map[string]any{
						"EditPage":    false,
						"Run":         &models.CourseRun{Title: title, Semester: semester, StudyProgram: sp, CourseLevel: cl, Status: status, StartDate: startDate, EndDate: endDate, Weeks: weeks},
						"Instructors": instructors,
					},
				})
				return
			}
		}

		// Parse excluded weeks
		var excludedWeeks models.ExcludedWeeks
		if excludedWeeksStr != "" {
			for _, part := range splitComma(excludedWeeksStr) {
				if trimmed := strings.TrimSpace(part); trimmed != "" {
					if w, err := strconv.Atoi(trimmed); err == nil {
						excludedWeeks = append(excludedWeeks, w)
					}
				}
			}
		}

		// Insert the new run
		result, err := db.Exec(`
			INSERT INTO course_runs (course_id, title, semester, study_program, course_level, instructor_id, status, start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open)
			VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
		`, course.ID, title, semesterStr, sp, cl, instructorID, status, startDate, endDate, weeks,
			func() string { b, _ := json.Marshal(excludedWeeks); return string(b) }(), testDateCount)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not create course run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new", http.StatusFound)
			return
		}

		runID, _ := result.LastInsertId()
		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns?edit="+strconv.FormatInt(runID, 10), http.StatusFound)
	}
}

// EditCourseRunForm shows the course run edit form.
func EditCourseRunForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		var run models.CourseRun
		var excludedJSON string
		err := db.QueryRow(`
			SELECT id, course_id, title, semester, study_program, course_level,
			       instructor_id, status, start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open
			FROM course_runs WHERE id = ? AND course_id = ?
		`, runID, course.ID).Scan(
			&run.ID, &run.CourseID, &run.Title,
			&run.Semester, &run.StudyProgram, &run.CourseLevel,
			&run.InstructorID, &run.Status, &run.StartDate, &run.EndDate,
			&run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
		)
		if err == sql.ErrNoRows {
			http.NotFound(w, r)
			return
		}
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)

		instructors := getInstructorOptions(db, course.ID, user.ID)

		tmpl.Render(w, "courses/courserun_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      ConsumeFlash(w, r),
			ActiveTab:  "instructor",
			Data: map[string]any{
			"EditPage":       true,
			"Run":            &run,
			"Instructors":    instructors,
			"InstructorValid":  run.InstructorID.Valid,
			"InstructorInt64":  func() int64 { if run.InstructorID.Valid { return run.InstructorID.Int64 } else { return -1 }; }(),
		},
		})
	}
}

// EditCourseRunPost handles course run editing.
func EditCourseRunPost(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		user := MustGetUser(r)
		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		title := strings.TrimSpace(r.FormValue("title"))
		semesterStr := strings.TrimSpace(r.FormValue("semester"))
		studyProgram := r.FormValue("study_program")
		courseLevel := r.FormValue("course_level")
		instructorIDStr := r.FormValue("instructor")
		status := r.FormValue("status")
		startDate := r.FormValue("start_date")
		endDate := r.FormValue("end_date")
		weeksStr := r.FormValue("weeks")
		excludedWeeksStr := r.FormValue("excluded_weeks")
		testDateCountStr := r.FormValue("test_date_count")

		if status == "" {
			status = "active"
		}
		weeks, _ := strconv.Atoi(weeksStr)
		if weeks <= 0 {
			weeks = 12
		}
		testDateCount, _ := strconv.Atoi(testDateCountStr)
		if testDateCount <= 0 {
			testDateCount = 6
		}

		// Parse instructor ID
		var instructorID sql.NullInt64
		if instructorIDStr != "" && instructorIDStr != "0" {
			id, _ := strconv.ParseInt(instructorIDStr, 10, 64)
			if id > 0 {
				instructorID = sql.NullInt64{Int64: id, Valid: true}
			}
		}

		var semester *string
		if semesterStr != "" {
			s := semesterStr
			semester = &s
		}

		if studyProgram != "" && studyProgram != "BIF" && studyProgram != "BWI" {
			studyProgram = ""
		}

		var sp, cl *string
		if studyProgram != "" {
			studyProgram = strings.ToUpper(studyProgram)
			if studyProgram == "BIF" || studyProgram == "BWI" {
				sp = &studyProgram
			}
		}
		if courseLevel != "" {
			courseLevel = strings.ToUpper(courseLevel)
			if courseLevel == "PRO-1" || courseLevel == "PRO-2" {
				cl = &courseLevel
			}
		}

		// Validate semester format (unless status is Demo)
		if semester != nil && *semester != "" && status != "demo" {
			if !semesterRegex.MatchString(*semester) {
				instructors := getInstructorOptions(db, course.ID, user.ID)
				tmpl.Render(w, "courses/courserun_form.html", PageData{
					User:       user,
					Course:     course,
					CourseUser: cu,
					Flash:      []FlashMessage{{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."}},
					ActiveTab:  "instructor",
					Data: map[string]any{
						"EditPage":    true,
						"Run":         &models.CourseRun{ID: runID, Title: title, Semester: semester, StudyProgram: sp, CourseLevel: cl, Status: status, StartDate: startDate, EndDate: endDate, Weeks: weeks},
						"Instructors": instructors,
					},
				})
				return
			}
		}

		// Parse excluded weeks
		var excludedWeeks models.ExcludedWeeks
		if excludedWeeksStr != "" {
			for _, part := range splitComma(excludedWeeksStr) {
				if trimmed := strings.TrimSpace(part); trimmed != "" {
					if w, err := strconv.Atoi(trimmed); err == nil && w > 0 && w <= 52 {
						excludedWeeks = append(excludedWeeks, w)
					}
				}
			}
		}

		// Update the run
		_, err := db.Exec(`
			UPDATE course_runs SET title = ?, semester = ?, study_program = ?, course_level = ?,
			       instructor_id = ?, status = ?, start_date = ?, end_date = ?, weeks = ?, excluded_weeks = ?, test_date_count = ?
			WHERE id = ? AND course_id = ?
		`, title, semesterStr, sp, cl, instructorID, status, startDate, endDate, weeks,
			func() string { b, _ := json.Marshal(excludedWeeks); return string(b) }(), testDateCount,
			runID, course.ID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not update course run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
	}
}

// getInstructorOptions returns all staff users and all course instructors.
func getInstructorOptions(db *sql.DB, courseID int64, currentUserID int64) []models.User {
	rows, err := db.Query(`
		SELECT u.id, u.email, u.username, u.password, u.first_name, u.last_name,
		       u.is_staff, u.is_superuser, u.is_active, u.date_joined
		FROM users u
		WHERE u.is_active = 1 AND (u.is_staff = 1 
			OR u.id IN (SELECT user_id FROM course_users WHERE course_id = ? AND is_instructor = 1))
		ORDER BY u.last_name, u.first_name, u.username
	`, courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var instructors []models.User
	for rows.Next() {
		var u models.User
		if err := rows.Scan(&u.ID, &u.Email, &u.Username, &u.Password, &u.FirstName, &u.LastName,
			&u.IsStaff, &u.IsSuperuser, &u.IsActive, &u.DateJoined); err != nil {
			continue
		}
		instructors = append(instructors, u)
	}
	return instructors
}

// CourseRunTestDatesForm shows the test dates page for a run.
func CourseRunTestDatesForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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
		var excludedJSON string
		err := db.QueryRow(`
			SELECT id, course_id, title, semester, study_program, course_level,
			       instructor_id, status, start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open
			FROM course_runs WHERE id = ? AND course_id = ?
		`, runID, course.ID).Scan(
			&run.ID, &run.CourseID, &run.Title,
			&run.Semester, &run.StudyProgram, &run.CourseLevel,
			&run.InstructorID, &run.Status, &run.StartDate, &run.EndDate,
			&run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
		)
		if err == sql.ErrNoRows {
			http.NotFound(w, r)
			return
		}
		json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)

		// Load test dates for this run with their registration counts
		type TestDateItem struct {
			TestDate          models.TestDate
			RegistrationCount int
		}

		tdRows, err := db.Query(`
			SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates 
			WHERE course_run_id = ? ORDER BY scheduled_at ASC
		`, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer tdRows.Close()

		var testDates []TestDateItem
		for tdRows.Next() {
			var item TestDateItem
			tdRows.Scan(&item.TestDate.ID, &item.TestDate.CourseRunID, &item.TestDate.ScheduledAt, &item.TestDate.RegistrationDeadline)

			db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ?`, item.TestDate.ID).Scan(&item.RegistrationCount)
			testDates = append(testDates, item)
		}

		tmpl.Render(w, "courses/course_run_testdates.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":         &run,
				"TestDates":   testDates,
			},
		})
	}
}

// CourseRunTestDatesPost handles the Create Test Dates form from the test dates page.
func CourseRunTestDatesPost(db *sql.DB) http.HandlerFunc {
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

		firstDateStr := r.FormValue("first_date")
		firstTimeStr := r.FormValue("first_time")
		intervalWeeksStr := r.FormValue("interval")
		numberOfTestsStr := r.FormValue("number_of_tests")
		skipDatesStr := r.FormValue("skip_dates")

		if firstDateStr == "" || firstTimeStr == "" {
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/testdates/", http.StatusFound)
			return
		}

		intervalWeeks, _ := strconv.Atoi(intervalWeeksStr)
		if intervalWeeks < 1 {
			intervalWeeks = 1
		}

		numberOfTests, _ := strconv.Atoi(numberOfTestsStr)
		if numberOfTests <= 0 {
			numberOfTests = 6
		}

		berlin, _ := time.LoadLocation("Europe/Berlin")
		firstDateTime, err := time.ParseInLocation("2006-01-02 15:04", firstDateStr+" "+firstTimeStr, berlin)
		if err != nil {
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/testdates/", http.StatusFound)
			return
		}

		// Parse skip dates
		skipSet := make(map[string]bool)
		if skipDatesStr != "" {
			for _, d := range splitComma(skipDatesStr) {
				if trimmed := strings.TrimSpace(d); trimmed != "" {
					skipSet[trimmed] = true
				}
			}
		}

		generated := 0
		current := firstDateTime
		count := numberOfTests
		for generated < count {
			dateKey := current.Format("2006-01-02")
			if !skipSet[dateKey] {
				deadline := time.Date(current.Year(), current.Month(), current.Day(), 0, 0, 0, 0, berlin)
				deadline = deadline.AddDate(0, 0, -1)

				db.Exec(`INSERT INTO test_dates (course_run_id, scheduled_at, registration_deadline) VALUES (?, ?, ?)`,
					runID, current, deadline)
				generated++
			}
			current = current.AddDate(0, 0, intervalWeeks*7)
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Created %d test dates.", generated)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/testdates/", http.StatusFound)
	}
}
