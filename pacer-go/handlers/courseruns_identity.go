package handlers

import (
	"database/sql"
	"encoding/json"
	"net/http"
	"regexp"
	"strconv"
	"strings"

	"pacer/models"
)

type courseRunItem struct {
	Run             models.CourseRun
	EnrollmentCount int
	TestDateCount   int
}

type courseRunForm struct {
	ID, Title, Semester, StudyProgram, CourseLevel, Status string
	InstructorID                                           string
	StartDate, EndDate                                     string
	Weeks, ExcludedWeeks, TestDateCount                    string
}

var semesterPattern = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

// ManageCourseRuns lists all runs by default. Filters are deliberately query
// parameters so a list URL remains shareable.
func ManageCourseRuns(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)
		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		status, scope := r.URL.Query().Get("status"), r.URL.Query().Get("scope")
		if status != "active" && status != "completed" && status != "demo" {
			status = "all"
		}
		if scope != "my" {
			scope = "all"
		}
		q := `SELECT cr.id, cr.course_id, cr.title, cr.semester, cr.study_program, cr.course_level,
			cr.instructor_id, u.username, cr.status, cr.start_date, cr.end_date, cr.weeks, cr.excluded_weeks,
			cr.test_date_count, cr.enrollment_open,
			(SELECT COUNT(*) FROM test_dates td WHERE td.course_run_id=cr.id),
			(SELECT COUNT(*) FROM course_run_enrollments e WHERE e.course_run_id=cr.id)
			FROM course_runs cr LEFT JOIN users u ON u.id=cr.instructor_id WHERE cr.course_id=?`
		args := []any{course.ID}
		if status != "all" {
			q += " AND cr.status=?"
			args = append(args, status)
		}
		if scope == "my" {
			q += " AND cr.instructor_id=?"
			args = append(args, user.ID)
		}
		q += " ORDER BY cr.semester IS NULL, cr.semester DESC, cr.study_program ASC, cr.course_level ASC"
		rows, err := db.Query(q, args...)
		if err != nil {
			http.Error(w, "db error", 500)
			return
		}
		defer rows.Close()
		var items []courseRunItem
		for rows.Next() {
			var it courseRunItem
			var semester, program, level, username sql.NullString
			var instructor sql.NullInt64
			var excluded string
			if err := rows.Scan(&it.Run.ID, &it.Run.CourseID, &it.Run.Title, &semester, &program, &level, &instructor, &username, &it.Run.Status, &it.Run.StartDate, &it.Run.EndDate, &it.Run.Weeks, &excluded, &it.Run.TestDateCount, &it.Run.EnrollmentOpen, &it.TestDateCount, &it.EnrollmentCount); err != nil {
				continue
			}
			it.Run.Semester = semester.String
			it.Run.StudyProgram = program.String
			it.Run.CourseLevel = level.String
			it.Run.InstructorName = username.String
			if instructor.Valid {
				v := instructor.Int64
				it.Run.InstructorID = &v
			}
			json.Unmarshal([]byte(excluded), &it.Run.ExcludedWeeks)
			items = append(items, it)
		}
		tmpl.Render(w, "courses/manage_course_runs.html", PageData{User: user, Course: course, CourseUser: cu, Flash: flash, ActiveTab: "instructor", Data: map[string]any{"CourseRuns": items, "StatusFilter": status, "Scope": scope}})
	}
}

func courseRunCandidates(db *sql.DB, courseID int64) []models.User {
	rows, err := db.Query(`SELECT DISTINCT u.id,u.username FROM users u LEFT JOIN course_users cu ON cu.user_id=u.id AND cu.course_id=? WHERE u.is_staff=1 OR cu.is_instructor=1 ORDER BY u.username`, courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()
	var users []models.User
	for rows.Next() {
		var u models.User
		if rows.Scan(&u.ID, &u.Username) == nil {
			users = append(users, u)
		}
	}
	return users
}
func renderCourseRunForm(w http.ResponseWriter, tmpl TemplateRenderer, user *models.User, course *models.Course, cu *models.CourseUser, flash []FlashMessage, form courseRunForm, candidates []models.User, edit bool) {
	tmpl.Render(w, "courses/course_run_form.html", PageData{User: user, Course: course, CourseUser: cu, Flash: flash, ActiveTab: "instructor", Data: map[string]any{"Form": form, "Candidates": candidates, "Edit": edit}})
}
func CourseRunNew(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		course, cu := requireInstructor(w, r, db, r.PathValue("slug"))
		if course == nil {
			return
		}
		renderCourseRunForm(w, tmpl, user, course, cu, ConsumeFlash(w, r), courseRunForm{Status: "active", Weeks: "12", TestDateCount: "6"}, courseRunCandidates(db, course.ID), false)
	}
}
func loadCourseRunForm(db *sql.DB, courseID, id int64) (courseRunForm, error) {
	var f courseRunForm
	var instructor sql.NullInt64
	var excluded string
	err := db.QueryRow(`SELECT id,title,COALESCE(semester,''),COALESCE(study_program,''),COALESCE(course_level,''),instructor_id,status,start_date,end_date,weeks,excluded_weeks,test_date_count FROM course_runs WHERE id=? AND course_id=?`, id, courseID).Scan(&f.ID, &f.Title, &f.Semester, &f.StudyProgram, &f.CourseLevel, &instructor, &f.Status, &f.StartDate, &f.EndDate, &f.Weeks, &excluded, &f.TestDateCount)
	if instructor.Valid {
		f.InstructorID = strconv.FormatInt(instructor.Int64, 10)
	}
	var weeks []int
	json.Unmarshal([]byte(excluded), &weeks)
	for i, n := range weeks {
		if i > 0 {
			f.ExcludedWeeks += ","
		}
		f.ExcludedWeeks += strconv.Itoa(n)
	}
	return f, err
}
func CourseRunEdit(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		course, cu := requireInstructor(w, r, db, r.PathValue("slug"))
		if course == nil {
			return
		}
		id, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		f, err := loadCourseRunForm(db, course.ID, id)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		renderCourseRunForm(w, tmpl, user, course, cu, ConsumeFlash(w, r), f, courseRunCandidates(db, course.ID), true)
	}
}
func formCourseRun(r *http.Request) (courseRunForm, []int, error) {
	if err := r.ParseForm(); err != nil {
		return courseRunForm{}, nil, err
	}
	f := courseRunForm{Title: r.FormValue("title"), Semester: r.FormValue("semester"), StudyProgram: r.FormValue("study_program"), CourseLevel: r.FormValue("course_level"), InstructorID: r.FormValue("instructor"), Status: r.FormValue("status"), StartDate: r.FormValue("start_date"), EndDate: r.FormValue("end_date"), Weeks: r.FormValue("weeks"), ExcludedWeeks: r.FormValue("excluded_weeks"), TestDateCount: r.FormValue("test_date_count")}
	if f.Status == "" {
		f.Status = "active"
	}
	var ew []int
	for _, s := range strings.Split(f.ExcludedWeeks, ",") {
		if s = strings.TrimSpace(s); s != "" {
			n, e := strconv.Atoi(s)
			if e != nil {
				return f, nil, e
			}
			ew = append(ew, n)
		}
	}
	return f, ew, nil
}
func saveCourseRun(db *sql.DB, courseID int64, f courseRunForm, excluded []int, id int64) error {
	data, _ := json.Marshal(excluded)
	weeks, _ := strconv.Atoi(f.Weeks)
	tests, _ := strconv.Atoi(f.TestDateCount)
	var instructor any
	if f.InstructorID != "" {
		if userID, err := strconv.ParseInt(f.InstructorID, 10, 64); err == nil {
			instructor = userID
		} else {
			// Accepting a username too keeps this control useful to clients which
			// identify its options by their mandated visible username.
			var userID int64
			if err := db.QueryRow(`SELECT id FROM users WHERE username = ?`, f.InstructorID).Scan(&userID); err != nil {
				return err
			}
			instructor = userID
		}
	}
	if id == 0 {
		_, err := db.Exec(`INSERT INTO course_runs (course_id,title,semester,study_program,course_level,instructor_id,status,start_date,end_date,weeks,excluded_weeks,test_date_count) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)`, courseID, f.Title, nullString(f.Semester), nullString(f.StudyProgram), nullString(f.CourseLevel), instructor, f.Status, f.StartDate, f.EndDate, weeks, string(data), tests)
		return err
	}
	_, err := db.Exec(`UPDATE course_runs SET title=?,semester=?,study_program=?,course_level=?,instructor_id=?,status=?,start_date=?,end_date=?,weeks=?,excluded_weeks=?,test_date_count=? WHERE id=? AND course_id=?`, f.Title, nullString(f.Semester), nullString(f.StudyProgram), nullString(f.CourseLevel), instructor, f.Status, f.StartDate, f.EndDate, weeks, string(data), tests, id, courseID)
	return err
}

// CourseRunTestDates is the run-local home for the dates that used to be
// embedded in the course-wide management screen.
func CourseRunTestDates(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		var run models.CourseRun
		if err := db.QueryRow(`SELECT id,course_id,title FROM course_runs WHERE id=? AND course_id=?`, runID, course.ID).Scan(&run.ID, &run.CourseID, &run.Title); err != nil {
			http.NotFound(w, r)
			return
		}
		type dateItem struct {
			Date          models.TestDate
			Registrations int
		}
		var dates []dateItem
		rows, err := db.Query(`SELECT id,course_run_id,scheduled_at,registration_deadline FROM test_dates WHERE course_run_id=? ORDER BY scheduled_at`, runID)
		if err == nil {
			defer rows.Close()
			for rows.Next() {
				var d dateItem
				rows.Scan(&d.Date.ID, &d.Date.CourseRunID, &d.Date.ScheduledAt, &d.Date.RegistrationDeadline)
				db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id=?`, d.Date.ID).Scan(&d.Registrations)
				dates = append(dates, d)
			}
		}
		tmpl.Render(w, "courses/course_run_test_dates.html", PageData{User: user, Course: course, CourseUser: cu, Flash: ConsumeFlash(w, r), ActiveTab: "instructor", Data: map[string]any{"Run": run, "Dates": dates}})
	}
}

func nullString(s string) any {
	if s == "" {
		return nil
	}
	return s
}
func CourseRunCreatePost(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return courseRunSavePost(db, tmpl, false)
}
func CourseRunEditPost(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return courseRunSavePost(db, tmpl, true)
}
func courseRunSavePost(db *sql.DB, tmpl TemplateRenderer, editing bool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		f, ew, err := formCourseRun(r)
		if err != nil {
			http.Error(w, "bad request", 400)
			return
		}
		id, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		if (f.Status != "active" && f.Status != "completed" && f.Status != "demo") || (f.StudyProgram != "" && f.StudyProgram != "BIF" && f.StudyProgram != "BWI") || (f.CourseLevel != "" && f.CourseLevel != "PRO-1" && f.CourseLevel != "PRO-2") {
			http.Error(w, "bad request", 400)
			return
		}
		if f.Status != "demo" && !semesterPattern.MatchString(f.Semester) {
			renderCourseRunForm(w, tmpl, user, course, cu, []FlashMessage{{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."}}, f, courseRunCandidates(db, course.ID), editing)
			return
		}
		if err := saveCourseRun(db, course.ID, f, ew, id); err != nil {
			http.Error(w, "db error", 500)
			return
		}
		message := "Course run created."
		if editing {
			message = "Course run updated."
		}
		SetFlash(w, FlashMessage{Type: "success", Message: message})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/", http.StatusSeeOther)
	}
}
