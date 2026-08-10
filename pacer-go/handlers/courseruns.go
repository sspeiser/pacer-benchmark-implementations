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

type instructorOption struct {
	ID       int64
	Username string
	Current  bool
}

var semesterPattern = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

// ManageCourseRuns presents all runs by default, with optional status and owner filters.
func ManageCourseRuns(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		course, cu := requireInstructor(w, r, db, r.PathValue("slug"))
		if course == nil {
			return
		}
		status, scope := r.URL.Query().Get("status"), r.URL.Query().Get("scope")
		query := `SELECT cr.id, cr.course_id, cr.title, COALESCE(cr.semester,''),
			COALESCE(cr.study_program,''), COALESCE(cr.course_level,''), cr.instructor_id,
			COALESCE(i.username,''), cr.status, cr.start_date, cr.end_date, cr.weeks,
			cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
			(SELECT COUNT(*) FROM test_dates td WHERE td.course_run_id=cr.id),
			(SELECT COUNT(*) FROM course_run_enrollments e WHERE e.course_run_id=cr.id)
			FROM course_runs cr LEFT JOIN users i ON i.id=cr.instructor_id WHERE cr.course_id=?`
		args := []any{course.ID}
		if status == "active" || status == "completed" || status == "demo" {
			query += ` AND cr.status=?`
			args = append(args, status)
		}
		if scope == "mine" {
			query += ` AND cr.instructor_id=?`
			args = append(args, user.ID)
		}
		query += ` ORDER BY cr.semester IS NULL OR cr.semester='', cr.semester DESC, COALESCE(cr.study_program,'') ASC, COALESCE(cr.course_level,'') ASC`
		rows, err := db.Query(query, args...)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()
		var items []courseRunItem
		for rows.Next() {
			var item courseRunItem
			var instructor sql.NullInt64
			var excluded string
			if err := rows.Scan(&item.Run.ID, &item.Run.CourseID, &item.Run.Title, &item.Run.Semester,
				&item.Run.StudyProgram, &item.Run.CourseLevel, &instructor, &item.Run.InstructorName,
				&item.Run.Status, &item.Run.StartDate, &item.Run.EndDate, &item.Run.Weeks, &excluded,
				&item.Run.TestDateCount, &item.Run.EnrollmentOpen, &item.TestDateCount, &item.EnrollmentCount); err != nil {
				continue
			}
			if instructor.Valid {
				id := instructor.Int64
				item.Run.InstructorID = &id
			}
			json.Unmarshal([]byte(excluded), &item.Run.ExcludedWeeks)
			items = append(items, item)
		}
		tmpl.Render(w, "courses/manage_course_runs.html", PageData{User: user, Course: course, CourseUser: cu,
			Flash: ConsumeFlash(w, r), ActiveTab: "instructor", Data: map[string]any{
				"CourseRuns": items, "StatusFilter": status, "Scope": scope,
			}})
	}
}

func NewCourseRunForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return courseRunForm(db, tmpl, false)
}

func EditCourseRunForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return courseRunForm(db, tmpl, true)
}

func courseRunForm(db *sql.DB, tmpl TemplateRenderer, editing bool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		course, cu := requireInstructor(w, r, db, r.PathValue("slug"))
		if course == nil {
			return
		}
		run := models.CourseRun{CourseID: course.ID, Status: "active", Weeks: 12, TestDateCount: 6, EnrollmentOpen: true}
		if editing {
			id, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
			if err := scanCourseRun(db, course.ID, id, &run); err != nil {
				http.NotFound(w, r)
				return
			}
		}
		options, err := loadInstructorOptions(db, course.ID, run.InstructorID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		tmpl.Render(w, "courses/course_run_form.html", PageData{User: user, Course: course, CourseUser: cu,
			Flash: ConsumeFlash(w, r), ActiveTab: "instructor", Data: map[string]any{
				"Run": run, "Editing": editing, "Instructors": options,
			}})
	}
}

func CreateCourseRun(db *sql.DB) http.HandlerFunc { return saveCourseRun(db, false) }
func UpdateCourseRun(db *sql.DB) http.HandlerFunc { return saveCourseRun(db, true) }

func saveCourseRun(db *sql.DB, editing bool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		course, _ := requireInstructor(w, r, db, r.PathValue("slug"))
		if course == nil {
			return
		}
		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		status := r.FormValue("status")
		if status != "active" && status != "completed" && status != "demo" {
			status = "active"
		}
		semester := r.FormValue("semester")
		if status != "demo" && !semesterPattern.MatchString(semester) {
			SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
			target := "/courses/" + course.Slug + "/instructor/courseruns/new/"
			if editing {
				target = "/courses/" + course.Slug + "/instructor/courseruns/" + r.PathValue("id") + "/edit/"
			}
			http.Redirect(w, r, target, http.StatusSeeOther)
			return
		}
		study, level := r.FormValue("study_program"), r.FormValue("course_level")
		if study != "BIF" && study != "BWI" {
			study = ""
		}
		if level != "PRO-1" && level != "PRO-2" {
			level = ""
		}
		var instructor any
		if id, err := strconv.ParseInt(r.FormValue("instructor"), 10, 64); err == nil && id > 0 {
			var valid int
			db.QueryRow(`SELECT COUNT(*) FROM users u WHERE u.id=? AND (u.is_staff=1 OR EXISTS (SELECT 1 FROM course_users cu WHERE cu.user_id=u.id AND cu.course_id=? AND cu.is_instructor=1))`, id, course.ID).Scan(&valid)
			if valid > 0 {
				instructor = id
			}
		}
		weeks, _ := strconv.Atoi(r.FormValue("weeks"))
		if weeks <= 0 {
			weeks = 12
		}
		testCount, _ := strconv.Atoi(r.FormValue("test_date_count"))
		if testCount <= 0 {
			testCount = 6
		}
		excluded := parseWeekList(r.FormValue("excluded_weeks"))
		excludedJSON, _ := json.Marshal(excluded)
		var err error
		if editing {
			id, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
			res, execErr := db.Exec(`UPDATE course_runs SET title=?,semester=?,study_program=?,course_level=?,instructor_id=?,status=?,start_date=?,end_date=?,weeks=?,excluded_weeks=?,test_date_count=? WHERE id=? AND course_id=?`,
				r.FormValue("title"), nullableString(semester), nullableString(study), nullableString(level), instructor, status, r.FormValue("start_date"), r.FormValue("end_date"), weeks, string(excludedJSON), testCount, id, course.ID)
			err = execErr
			if err == nil {
				if n, _ := res.RowsAffected(); n == 0 {
					http.NotFound(w, r)
					return
				}
			}
		} else {
			_, err = db.Exec(`INSERT INTO course_runs(course_id,title,semester,study_program,course_level,instructor_id,status,start_date,end_date,weeks,excluded_weeks,test_date_count) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)`,
				course.ID, r.FormValue("title"), nullableString(semester), nullableString(study), nullableString(level), instructor, status, r.FormValue("start_date"), r.FormValue("end_date"), weeks, string(excludedJSON), testCount)
		}
		if err != nil {
			http.Error(w, "Could not save course run.", http.StatusBadRequest)
			return
		}
		message := "Course run created."
		if editing {
			message = "Course run updated."
		}
		SetFlash(w, FlashMessage{Type: "success", Message: message})
		http.Redirect(w, r, "/courses/"+course.Slug+"/instructor/courseruns/", http.StatusSeeOther)
	}
}

func scanCourseRun(db *sql.DB, courseID, id int64, run *models.CourseRun) error {
	var semester, study, level sql.NullString
	var instructor sql.NullInt64
	var excluded string
	err := db.QueryRow(`SELECT id,course_id,title,semester,study_program,course_level,instructor_id,status,start_date,end_date,weeks,excluded_weeks,test_date_count,enrollment_open FROM course_runs WHERE id=? AND course_id=?`, id, courseID).Scan(
		&run.ID, &run.CourseID, &run.Title, &semester, &study, &level, &instructor, &run.Status, &run.StartDate, &run.EndDate, &run.Weeks, &excluded, &run.TestDateCount, &run.EnrollmentOpen)
	if err != nil {
		return err
	}
	run.Semester, run.StudyProgram, run.CourseLevel = semester.String, study.String, level.String
	if instructor.Valid {
		v := instructor.Int64
		run.InstructorID = &v
	}
	json.Unmarshal([]byte(excluded), &run.ExcludedWeeks)
	return nil
}

func loadInstructorOptions(db *sql.DB, courseID int64, current *int64) ([]instructorOption, error) {
	currentID := int64(0)
	if current != nil {
		currentID = *current
	}
	rows, err := db.Query(`SELECT DISTINCT u.id,u.username FROM users u LEFT JOIN course_users cu ON cu.user_id=u.id AND cu.course_id=? WHERE u.is_staff=1 OR cu.is_instructor=1 OR u.id=? ORDER BY u.username`, courseID, currentID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var options []instructorOption
	for rows.Next() {
		var o instructorOption
		if err := rows.Scan(&o.ID, &o.Username); err != nil {
			return nil, err
		}
		o.Current = o.ID == currentID
		options = append(options, o)
	}
	return options, rows.Err()
}

func parseWeekList(value string) []int {
	var weeks []int
	for _, part := range strings.FieldsFunc(value, func(r rune) bool { return r == ',' || r == ' ' || r == ';' }) {
		if n, err := strconv.Atoi(part); err == nil && n > 0 {
			weeks = append(weeks, n)
		}
	}
	return weeks
}
func nullableString(s string) any {
	if s == "" {
		return nil
	}
	return s
}
