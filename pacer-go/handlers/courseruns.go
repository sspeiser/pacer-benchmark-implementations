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
	"pacer/services"
)

// DBPool is set from main.go after database initialization.
var DBPool *sql.DB

const semesterPattern = `^\d{4}-(SS|WS)$`

// CourseRunHandler dispatches all course-run requests.
func CourseRunHandler(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		userID := MustGetUser(r).ID

		course, cu, err := LoadCourseAndCourseUser(db, slug, userID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if cu == nil || !cu.IsInstructor {
			http.Error(w, "forbidden", http.StatusForbidden)
			return
		}

		prefix := "/courses/" + slug + "/instructor/courseruns"
		rest := strings.TrimPrefix(r.URL.Path, prefix)
		subpath := ""
		if rest != "" && rest != "/" {
			subpath = strings.Trim(rest, "/")
		}

		switch subpath {
		case "new":
			if r.Method == http.MethodGet {
				createCourseRunForm(db, tmpl, course, cu)(w, r)
			} else {
				createCourseRunPost(w, r, slug, course.ID)
			}
		default:
			parts := strings.Split(subpath, "/")
			runIDStr := parts[0]
			runID, err := strconv.ParseInt(runIDStr, 10, 64)
			if err != nil {
				http.NotFound(w, r)
				return
			}

			var actualCourseID int64
			err = db.QueryRow(`SELECT course_id FROM course_runs WHERE id = ?`, runID).Scan(&actualCourseID)
			if err != nil || actualCourseID != course.ID {
				http.NotFound(w, r)
				return
			}

			subaction := ""
			if len(parts) >= 2 && parts[1] != "" {
				subaction = parts[1]
			}
			switch subaction {
			case "":
				listCourseRuns(db, tmpl, course, cu)(w, r)
			case "edit":
				if r.Method == http.MethodGet {
					editCourseRunForm(db, tmpl, course, cu, runID)(w, r)
				} else {
					editCourseRunPost(w, r, slug, runID, course.ID)
				}
			case "schedule":
				courseRunSchedule(db, tmpl, course, cu, runID)(w, r)
			case "create-test-dates":
				if r.Method == http.MethodGet {
					createTestDatesForm(db, tmpl, course, cu, runID)(w, r)
				} else {
					createTestDatesPost(w, r, slug, runID)
				}
			case "create-test-dates-inline":
				if r.Method == http.MethodGet {
					createTestDatesInlineForm(db, tmpl, course, cu, runID)(w, r)
				} else {
					createTestDatesInlinePost(w, r, slug, runID)
				}
			default:
				http.NotFound(w, r)
			}
		}
	}
}

func listCourseRuns(db *sql.DB, tmpl TemplateRenderer, course *models.Course, cu *models.CourseUser) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		flash := ConsumeFlash(w, r)

		statusFilter := r.URL.Query().Get("status")
		scope := r.URL.Query().Get("scope")

		rows, err := getCourseRunsQuery(db, user.ID, course.ID, statusFilter, scope)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type RunItem struct {
			Run              models.CourseRun
			RunStatusClass   string
			RunStatusLabel   string
			Instructor       *models.User
			TestDatesCount   int
			EnrollmentCount  int
		}
		var runItems []RunItem
		for rows.Next() {
			var item RunItem
			var sem, prog, lvl sql.NullString
			var instrID sql.NullInt64
			if err := rows.Scan(
				&item.Run.ID, &item.Run.CourseID, &item.Run.Title,
				&sem, &prog, &lvl, &instrID, &item.Run.Status,
				&item.Run.StartDate, &item.Run.EndDate, &item.Run.Weeks,
			); err != nil {
				continue
			}

			item.Run.Semester = sqlToStrPtr(sem)
			item.Run.StudyProgram = sqlToStrPtr(prog)
			item.Run.CourseLevel = sqlToStrPtr(lvl)
			item.Run.InstructorID = sqlToIDPtr(instrID)
			item.RunStatusClass, item.RunStatusLabel = runStatusBadge(item.Run.Status)

			if instrID.Valid {
				var u models.User
				db.QueryRow(`SELECT id, email, username, first_name, last_name FROM users WHERE id = ?`, instrID.Int64).Scan(
					&u.ID, &u.Email, &u.Username, &u.FirstName, &u.LastName)
				item.Instructor = &u
			}

			db.QueryRow(`SELECT COUNT(*) FROM test_dates WHERE course_run_id = ?`, item.Run.ID).Scan(&item.TestDatesCount)
			db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ?`, item.Run.ID).Scan(&item.EnrollmentCount)

			runItems = append(runItems, item)
		}

		tmpl.Render(w, "courses/courseruns_list.html", PageData{
			User:       user, Course: course, CourseUser: cu, Flash: flash, ActiveTab: "instructor",
			Data: map[string]any{"CourseRuns": runItems, "StatusFilter": statusFilter, "ScopeFilter": scope},
		})
	}
}

func createCourseRunForm(db *sql.DB, tmpl TemplateRenderer, course *models.Course, cu *models.CourseUser) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		instructors := loadInstructorOptions(db, user.ID, course.ID)
		tmpl.Render(w, "courses/courseruns_form.html", PageData{
			User: user, Course: course, CourseUser: cu, ActiveTab: "instructor",
			Data: map[string]any{"Instructors": instructors, "IsEditForm": false, "Run": &models.CourseRun{}},
		})
	}
}

func createCourseRunPost(w http.ResponseWriter, r *http.Request, slug string, courseID int64) {
	if err := r.ParseForm(); err != nil {
		http.Error(w, "bad request", http.StatusBadRequest)
		return
	}

	title := r.FormValue("title")
	semester := r.FormValue("semester")
	studyProgram := r.FormValue("study_program")
	courseLevel := r.FormValue("course_level")
	status := strings.ToLower(r.FormValue("status"))

	if title == "" {
		SetFlash(w, FlashMessage{Type: "error", Message: "Title is required."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new/", http.StatusFound)
		return
	}
	if status != "active" && status != "completed" && status != "demo" {
		status = "active"
	}
	if status != "demo" && semester != "" {
		matched, _ := regexp.MatchString(semesterPattern, semester)
		if !matched {
			SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new/", http.StatusFound)
			return
		}
	}

	weeks := 12
	if ws := r.FormValue("weeks"); ws != "" { if wv, err := strconv.Atoi(ws); err == nil && wv > 0 { weeks = wv } }
	tc := 6
	if tcs := r.FormValue("test_date_count"); tcs != "" { if tv, err := strconv.Atoi(tcs); err == nil && tv > 0 { tc = tv } }

	var instructorID *int64
	if iStr := r.FormValue("instructor"); iStr != "" { if id, err := strconv.ParseInt(iStr, 10, 64); err == nil { instructorID = &id } }

	_, err := DBPool.Exec(`INSERT INTO course_runs (course_id,title,semester,study_program,course_level,instructor_id,status,start_date,end_date,weeks,test_date_count) VALUES(?,?,?,?,?,?,?,?,?,?,?)`,
		courseID, title, sqlToStrPtr2(semester), sqlToStrPtr2(studyProgram), sqlToStrPtr2(courseLevel), instructorID, status, r.FormValue("start_date"), r.FormValue("end_date"), weeks, tc)
	if err != nil {
		SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("Could not create course run: %v", err)})
	} else {
		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
	}
	http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/", http.StatusFound)
}

func editCourseRunForm(db *sql.DB, tmpl TemplateRenderer, course *models.Course, cu *models.CourseUser, runID int64) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)

		var run models.CourseRun
		var sem, prog, lvl sql.NullString
		var instrID sql.NullInt64
		db.QueryRow(`SELECT id,course_id,title,semester,study_program,course_level,instructor_id,status,start_date,end_date,weeks
			FROM course_runs WHERE id=? AND course_id=?`, runID, course.ID).Scan(
			&run.ID, &run.CourseID, &run.Title, &sem, &prog, &lvl, &instrID, &run.Status,
			&run.StartDate, &run.EndDate, &run.Weeks)
		run.Semester = sqlToStrPtr(sem)
		run.StudyProgram = sqlToStrPtr(prog)
		run.CourseLevel = sqlToStrPtr(lvl)
		run.InstructorID = sqlToIDPtr(instrID)

		instructors := loadInstructorOptions(db, user.ID, course.ID)

		tmpl.Render(w, "courses/courseruns_form.html", PageData{
			User: user, Course: course, CourseUser: cu, ActiveTab: "instructor",
			Data: map[string]any{"Instructors": instructors, "IsEditForm": true, "Run": &run},
		})
	}
}

func editCourseRunPost(w http.ResponseWriter, r *http.Request, slug string, runID int64, courseID int64) {
	if err := r.ParseForm(); err != nil {
		http.Error(w, "bad request", http.StatusBadRequest)
		return
	}

	title := r.FormValue("title")
	semester := r.FormValue("semester")
	studyProgram := r.FormValue("study_program")
	courseLevel := r.FormValue("course_level")
	status := strings.ToLower(r.FormValue("status"))

	if title == "" {
		SetFlash(w, FlashMessage{Type: "error", Message: "Title is required."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/edit/", http.StatusFound)
		return
	}
	if status != "active" && status != "completed" && status != "demo" {
		status = "active"
	}
	if status != "demo" && semester != "" {
		matched, _ := regexp.MatchString(semesterPattern, semester)
		if !matched {
			SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/edit/", http.StatusFound)
			return
		}
	}

	weeks := 12
	if ws := r.FormValue("weeks"); ws != "" { if wv, err := strconv.Atoi(ws); err == nil && wv > 0 { weeks = wv } }
	tc := 6
	if tcs := r.FormValue("test_date_count"); tcs != "" { if tv, err := strconv.Atoi(tcs); err == nil && tv > 0 { tc = tv } }

	var instructorID *int64
	if iStr := r.FormValue("instructor"); iStr != "" { if id, err := strconv.ParseInt(iStr, 10, 64); err == nil { instructorID = &id } }

	_, err := DBPool.Exec(`UPDATE course_runs SET title=?,semester=?,study_program=?,course_level=?,instructor_id=?,status=?,start_date=?,end_date=?,weeks=?,test_date_count=? WHERE id=? AND course_id=?`,
		title, sqlToStrPtr2(semester), sqlToStrPtr2(studyProgram), sqlToStrPtr2(courseLevel), instructorID, status, r.FormValue("start_date"), r.FormValue("end_date"), weeks, tc, runID, courseID)
	if err != nil {
		SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("Could not update course run: %v", err)})
	} else {
		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
	}
	http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/", http.StatusFound)
}

func courseRunSchedule(db *sql.DB, tmpl TemplateRenderer, course *models.Course, cu *models.CourseUser, runID int64) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		flash := ConsumeFlash(w, r)

		var run models.CourseRun
		var excludedJSON string
		db.QueryRow(`SELECT id,course_id,title,start_date,end_date,weeks,excluded_weeks,test_date_count,enrollment_open
			FROM course_runs WHERE id=? AND course_id=?`, runID, course.ID).Scan(
			&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.EndDate,
			&run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen)
		json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)

		tdRows, _ := db.Query(`SELECT id,course_run_id,scheduled_at,registration_deadline FROM test_dates WHERE course_run_id=? ORDER BY scheduled_at ASC`, runID)
		var testDates []models.TestDate
		if tdRows != nil {
			for tdRows.Next() {
				var td models.TestDate
				tdRows.Scan(&td.ID, &td.CourseRunID, &td.ScheduledAt, &td.RegistrationDeadline)
				testDates = append(testDates, td)
			}
			tdRows.Close()
		}

		weeks, _ := services.BuildCourseRunSchedule(run, testDates)

		tmpl.Render(w, "courses/course_run_schedule.html", PageData{
			User: user, Course: course, CourseUser: cu, Flash: flash, ActiveTab: "instructor",
			Data: map[string]any{"Run": run, "Weeks": weeks},
		})
	}
}

func createTestDatesForm(db *sql.DB, tmpl TemplateRenderer, course *models.Course, cu *models.CourseUser, runID int64) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		flash := ConsumeFlash(w, r)

		var run models.CourseRun
		db.QueryRow(`SELECT id,course_id,title,start_date,test_date_count FROM course_runs WHERE id=? AND course_id=?`, runID, course.ID).Scan(
			&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.TestDateCount)

		tdRows, _ := db.Query(`SELECT id,scheduled_at,registration_deadline FROM test_dates WHERE course_run_id=? ORDER BY scheduled_at`, runID)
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
			User: user, Course: course, CourseUser: cu, Flash: flash, ActiveTab: "instructor",
			Data: map[string]any{"Run": run, "ExistingDates": existing},
		})
	}
}

func createTestDatesPost(w http.ResponseWriter, r *http.Request, slug string, runID int64) {
	if err := r.ParseForm(); err != nil {
		http.Error(w, "bad request", http.StatusBadRequest)
		return
	}

	firstDateStr := r.FormValue("first_date")
	firstTimeStr := r.FormValue("first_time")
	intervalWeeksStr := r.FormValue("interval")
	numberOfTestsStr := r.FormValue("number_of_tests")

	if firstDateStr == "" || firstTimeStr == "" {
		SetFlash(w, FlashMessage{Type: "error", Message: "First date and time are required."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/create-test-dates/", http.StatusFound)
		return
	}

	intervalWeeks := 1
	if iwStr := intervalWeeksStr; iwStr != "" { if iw, err := strconv.Atoi(iwStr); err == nil && iw > 0 { intervalWeeks = iw } }
	numberOfTests := 6
	if ntStr := numberOfTestsStr; ntStr != "" { if nt, err := strconv.Atoi(ntStr); err == nil && nt > 0 { numberOfTests = nt } }

	berlin, _ := time.LoadLocation("Europe/Berlin")
	firstDateTime, err := time.ParseInLocation("2006-01-02 15:04", firstDateStr+" "+firstTimeStr, berlin)
	if err != nil {
		SetFlash(w, FlashMessage{Type: "error", Message: "Invalid date/time format."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/create-test-dates/", http.StatusFound)
		return
	}

	current := firstDateTime
	generated := 0
	for generated < numberOfTests {
		deadline := time.Date(current.Year(), current.Month(), current.Day(), 0, 0, 0, 0, berlin).AddDate(0, 0, -1)
		DBPool.Exec(`INSERT INTO test_dates (course_run_id,scheduled_at,registration_deadline) VALUES(?,?,?)`, runID, current, deadline)
		generated++
		current = current.AddDate(0, 0, intervalWeeks*7)
	}

	SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Created %d test dates.", generated)})
	http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/", http.StatusFound)
}

func createTestDatesInlineForm(db *sql.DB, tmpl TemplateRenderer, course *models.Course, cu *models.CourseUser, runID int64) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		var run models.CourseRun
		db.QueryRow(`SELECT id,title FROM course_runs WHERE id=? AND course_id=?`, runID, course.ID).Scan(&run.ID, &run.Title)

		tmpl.Render(w, "courses/create_test_dates_inline.html", PageData{
			User: user, Course: course, CourseUser: cu, ActiveTab: "instructor",
			Data: map[string]any{"Run": run},
		})
	}
}

func createTestDatesInlinePost(w http.ResponseWriter, r *http.Request, slug string, runID int64) {
	if err := r.ParseForm(); err != nil {
		http.Error(w, "bad request", http.StatusBadRequest)
		return
	}

	firstDateStr := r.FormValue("first_date")
	firstTimeStr := r.FormValue("first_time")
	intervalWeeksStr := r.FormValue("interval")
	numberOfTestsStr := r.FormValue("number_of_tests")

	if firstDateStr == "" || firstTimeStr == "" {
		SetFlash(w, FlashMessage{Type: "error", Message: "First date and time are required."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/create-test-dates/", http.StatusFound)
		return
	}

	intervalWeeks := 1
	if iwStr := intervalWeeksStr; iwStr != "" { if iw, err := strconv.Atoi(iwStr); err == nil && iw > 0 { intervalWeeks = iw } }
	numberOfTests := 6
	if ntStr := numberOfTestsStr; ntStr != "" { if nt, err := strconv.Atoi(ntStr); err == nil && nt > 0 { numberOfTests = nt } }

	berlin, _ := time.LoadLocation("Europe/Berlin")
	firstDateTime, err := time.ParseInLocation("2006-01-02 15:04", firstDateStr+" "+firstTimeStr, berlin)
	if err != nil {
		SetFlash(w, FlashMessage{Type: "error", Message: "Invalid date/time format."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/create-test-dates/", http.StatusFound)
		return
	}

	current := firstDateTime
	generated := 0
	for generated < numberOfTests {
		deadline := time.Date(current.Year(), current.Month(), current.Day(), 0, 0, 0, 0, berlin).AddDate(0, 0, -1)
		DBPool.Exec(`INSERT INTO test_dates (course_run_id,scheduled_at,registration_deadline) VALUES(?,?,?)`, runID, current, deadline)
		generated++
		current = current.AddDate(0, 0, intervalWeeks*7)
	}

	SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Created %d test dates.", generated)})
	http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/", http.StatusFound)
}

func getCourseRunsQuery(db *sql.DB, userID int64, courseID int64, statusFilter, scope string) (*sql.Rows, error) {
	var whereParts []string
	var args []any
	if statusFilter != "" && statusFilter != "all" {
		whereParts = append(whereParts, "LOWER(cr.status) = ?")
		args = append(args, strings.ToLower(statusFilter))
	}
	if scope == "my-runs" {
		whereParts = append(whereParts, "cr.instructor_id = ?")
		args = append(args, userID)
	}

	var whereClause string
	if len(whereParts) > 0 {
		whereClause = "WHERE " + strings.Join(whereParts, " AND ")
	}

	sortedQuery := fmt.Sprintf(`
		SELECT cr.id,cr.course_id,cr.title,cr.semester,cr.study_program,cr.course_level,cr.instructor_id,cr.status,
		       cr.start_date,cr.end_date,cr.weeks
		FROM course_runs cr
		%s
		ORDER BY
			CASE WHEN cr.semester IS NULL OR cr.semester = '' THEN 1 ELSE 0 END ASC,
			cr.semester DESC,
			cr.study_program ASC,
			cr.course_level ASC`, whereClause)

	return db.Query(sortedQuery, args...)
}

func loadInstructorOptions(db *sql.DB, currentUserID int64, courseID int64) []models.User {
	rows, err := db.Query(`
		SELECT DISTINCT u.id,u.email,u.username,u.first_name,u.last_name
		FROM users u
		LEFT JOIN course_users cu ON cu.user_id = u.id AND cu.course_id = ? AND cu.is_instructor = 1
		WHERE u.is_staff = 1 OR cu.is_instructor = 1
		ORDER BY u.username ASC`, courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var result []models.User
	for rows.Next() {
		var u models.User
		rows.Scan(&u.ID, &u.Email, &u.Username, &u.FirstName, &u.LastName)
		result = append(result, u)
	}
	return result
}

func sqlToStrPtr(s sql.NullString) *string {
	if !s.Valid || s.String == "" { return nil }
	return &s.String
}
func sqlToStrPtr2(s string) *string { if s == "" { return nil }; return &s }
func sqlToIDPtr(n sql.NullInt64) *int64 { if !n.Valid { return nil }; return &n.Int64 }

func runStatusBadge(status string) (cssClass, label string) {
	switch strings.ToLower(status) {
	case "active": return "status-active", "Active"
	case "completed": return "status-completed", "Completed"
	case "demo": return "status-demo", "Demo"
	default: return "status-grey", status
	}
}
