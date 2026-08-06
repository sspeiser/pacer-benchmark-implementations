package handlers

import (
	"database/sql"
	"net/http"
	"pacer/models"
	"regexp"
	"strconv"
	"strings"
)

var semesterRE = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

type runFormData struct {
	Run    models.CourseRun
	Users  []models.User
	IsEdit bool
}

func loadRunUsers(db *sql.DB, courseID int64) []models.User {
	rows, _ := db.Query(`SELECT DISTINCT u.id,u.email,u.username,u.first_name,u.last_name,u.is_staff,u.is_superuser,u.is_active,u.password,u.date_joined FROM users u LEFT JOIN course_users cu ON cu.user_id=u.id AND cu.course_id=? WHERE u.is_staff=1 OR cu.is_instructor=1 ORDER BY u.username`, courseID)
	var out []models.User
	if rows == nil {
		return out
	}
	defer rows.Close()
	for rows.Next() {
		var u models.User
		rows.Scan(&u.ID, &u.Email, &u.Username, &u.FirstName, &u.LastName, &u.IsStaff, &u.IsSuperuser, &u.IsActive, &u.Password, &u.DateJoined)
		out = append(out, u)
	}
	return out
}
func loadRun(db *sql.DB, id, courseID int64) (models.CourseRun, error) {
	var r models.CourseRun
	var ex string
	err := db.QueryRow(`SELECT id,course_id,title,semester,study_program,course_level,instructor_id,status,start_date,end_date,weeks,excluded_weeks,test_date_count,enrollment_open FROM course_runs WHERE id=? AND course_id=?`, id, courseID).Scan(&r.ID, &r.CourseID, &r.Title, &r.Semester, &r.StudyProgram, &r.CourseLevel, &r.InstructorID, &r.Status, &r.StartDate, &r.EndDate, &r.Weeks, &ex, &r.TestDateCount, &r.EnrollmentOpen)
	return r, err
}
func CourseRunForm(db *sql.DB, tmpl TemplateRenderer, edit bool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		data := runFormData{Users: loadRunUsers(db, course.ID), IsEdit: edit}
		if edit {
			id, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
			var err error
			data.Run, err = loadRun(db, id, course.ID)
			if err != nil {
				http.NotFound(w, r)
				return
			}
		}
		tmpl.Render(w, "courses/course_run_form.html", PageData{User: user, Course: course, CourseUser: cu, Flash: ConsumeFlash(w, r), ActiveTab: "instructor", Data: map[string]any{"Form": data}})
	}
}
func CourseRunSave(db *sql.DB, edit bool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		r.ParseForm()
		status := strings.ToLower(r.FormValue("status"))
		if status != "completed" && status != "demo" {
			status = "active"
		}
		semester := r.FormValue("semester")
		if status != "demo" && !semesterRE.MatchString(semester) {
			SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
			target := "/courses/" + slug + "/instructor/courseruns/new/"
			if edit {
				target = "/courses/" + slug + "/instructor/courseruns/" + r.PathValue("id") + "/edit/"
			}
			http.Redirect(w, r, target, http.StatusSeeOther)
			return
		}
		instructor, _ := strconv.ParseInt(r.FormValue("instructor"), 10, 64)
		weeks, _ := strconv.Atoi(r.FormValue("weeks"))
		if weeks == 0 {
			weeks = 12
		}
		count, _ := strconv.Atoi(r.FormValue("test_date_count"))
		if count == 0 {
			count = 6
		}
		ex := r.FormValue("excluded_weeks")
		if ex == "" {
			ex = "[]"
		}
		var err error
		if edit {
			id, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
			_, err = db.Exec(`UPDATE course_runs SET title=?,semester=NULLIF(?,''),study_program=NULLIF(?,''),course_level=NULLIF(?,''),instructor_id=NULLIF(?,0),status=?,start_date=?,end_date=?,weeks=?,excluded_weeks=?,test_date_count=? WHERE id=? AND course_id=?`, r.FormValue("title"), semester, r.FormValue("study_program"), r.FormValue("course_level"), instructor, status, r.FormValue("start_date"), r.FormValue("end_date"), weeks, ex, count, id, course.ID)
		} else {
			_, err = db.Exec(`INSERT INTO course_runs(course_id,title,semester,study_program,course_level,instructor_id,status,start_date,end_date,weeks,excluded_weeks,test_date_count) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)`, course.ID, r.FormValue("title"), semester, r.FormValue("study_program"), r.FormValue("course_level"), instructor, status, r.FormValue("start_date"), r.FormValue("end_date"), weeks, ex, count)
		}
		if err != nil {
			http.Error(w, "database error", 500)
			return
		}
		msg := "Course run created."
		if edit {
			msg = "Course run updated."
		}
		SetFlash(w, FlashMessage{Type: "success", Message: msg})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusSeeOther)
	}
}
