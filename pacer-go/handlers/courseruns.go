package handlers

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"net/http"
	"regexp"
	"sort"
	"strconv"
	"strings"

	"pacer/models"
)

var semesterRe = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

// courseRunList shows the course run list for a course.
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
		scopeFilter := r.URL.Query().Get("scope")

		query := `SELECT id, course_id, title, semester, study_program, course_level, status, instructor_id,` +
			` start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open` +
			` FROM course_runs WHERE course_id = ?`

		var args []any
		args = append(args, course.ID)

		if statusFilter != "" && statusFilter != "all" {
			query += ` AND status = ?`
			args = append(args, statusFilter)
		}

		// Scope filter: show only the current user's runs.
		if scopeFilter == "mine" {
			query += ` AND instructor_id = ?`
			args = append(args, user.ID)
		}

		query += ` ORDER BY` +
			` CASE WHEN semester IS NULL THEN 1 ELSE 0 END,` +
			` semester DESC,` +
			` study_program ASC,` +
			` course_level ASC`

		rows, err := db.Query(query, args...)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var runItems []courseRunListItem
		for rows.Next() {
			var item courseRunListItem
			var semester, studyProg, courseLvl sql.NullString
			var instrID sql.NullInt64
			var excludedJSON string
			if err := rows.Scan(
				&item.Run.ID, &item.Run.CourseID, &item.Run.Title,
				&semester, &studyProg, &courseLvl,
				&item.Run.Status, &instrID,
				&item.Run.StartDate, &item.Run.EndDate,
				&item.Run.Weeks, &excludedJSON,
				&item.Run.TestDateCount, &item.Run.EnrollmentOpen,
			); err != nil {
				continue
			}
			item.Run.Semester = nullableToPtr(semester)
			item.Run.StudyProgram = nullableToPtr(studyProg)
			item.Run.CourseLevel = nullableToPtr(courseLvl)
			item.Run.InstructorID = nullableInt64ToPtr(instrID)
			json.Unmarshal([]byte(excludedJSON), &item.Run.ExcludedWeeks)

			// Load instructor name.
			if item.Run.InstructorID != nil {
				var u models.User
				err2 := db.QueryRow(`SELECT id, username FROM users WHERE id = ?`, *item.Run.InstructorID).Scan(&u.ID, &u.Username)
				if err2 == nil {
					item.InstructorName = u.Username
				}
			}

			// Test date count.
			db.QueryRow(`SELECT COUNT(*) FROM test_dates WHERE course_run_id = ?`, item.Run.ID).Scan(&item.TestDateCount)

			// Enrollment count.
			db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ?`, item.Run.ID).Scan(&item.EnrollmentCount)

			runItems = append(runItems, item)
		}

		sort.Slice(runItems, func(i, j int) bool {
			a, b := runItems[i].Run, runItems[j].Run
			// nil semester sorts last.
			if a.Semester == nil && b.Semester != nil {
				return false
			}
			if b.Semester == nil && a.Semester != nil {
				return true
			}
			if a.Semester != nil && b.Semester != nil {
				if *a.Semester != *b.Semester {
					return *a.Semester > *b.Semester
				}
			}
			// Then study program ascending, nils last.
			spa := a.StudyProgram; spb := b.StudyProgram
			if spa == nil && spb != nil {
				return false
			}
			if spb == nil && spa != nil {
				return true
			}
			if spa != nil && spb != nil {
				if *spa != *spb {
					return *spa < *spb
				}
			}
			// Then course level ascending, nils last.
			cpa := a.CourseLevel; cpb := b.CourseLevel
			if cpa == nil && cpb != nil {
				return false
			}
			if cpb == nil && cpa != nil {
				return true
			}
			if cpa != nil && cpb != nil {
				if *cpa != *cpb {
					return *cpa < *cpb
				}
			}
			return false
		})

		tmpl.Render(w, "courses/course_run_list.html", PageData{
			User:         user,
			Course:       course,
			CourseUser:   cu,
			Flash:        flash,
			ActiveTab:    "instructor",
			Data: map[string]any{
				"CourseRuns":   runItems,
				"StatusFilter": statusFilter,
				"ScopeFilter":  scopeFilter,
			},
		})
	}
}

// courseRunListItem bundles a run with its display metadata.
type courseRunListItem struct {
	Run             models.CourseRun
	InstructorName  string
	TestDateCount   int
	EnrollmentCount int
}

func nullableToPtr(s sql.NullString) *string {
	if !s.Valid {
		return nil
	}
	v := s.String
	return &v
}

func nullableInt64ToPtr(n sql.NullInt64) *int64 {
	if !n.Valid {
		return nil
	}
	v := n.Int64
	return &v
}

// CourseRunCreate shows the create form.
func CourseRunCreate(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		instructors := instructorOptions(db, user, course.ID)

		tmpl.Render(w, "courses/course_run_new.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Instructors": instructors,
			},
		})
	}
}

// instructorOptions returns all staff users plus course instructors for select options.
func instructorOptions(db *sql.DB, current_user *models.User, courseID int64) []instructorOption {
	var opts []instructorOption

	// Staff users.
	rows, err := db.Query(`SELECT id, username FROM users WHERE is_staff = 1`)
	if err == nil {
		for rows.Next() {
			var id int64
			var uname string
			rows.Scan(&id, &uname)
			opts = append(opts, instructorOption{ID: id, Username: uname})
		}
		rows.Close()
	}

	// Course instructors (deduplicate vs staff).
	idSet := make(map[int64]bool)
	for _, o := range opts {
		idSet[o.ID] = true
	}

	rows2, err2 := db.Query(`SELECT cu.user_id, u.username FROM course_users cu JOIN users u ON u.id = cu.user_id WHERE cu.course_id = ? AND cu.is_instructor = 1`, courseID)
	if err2 == nil {
		for rows2.Next() {
			var uid int64
			var uname string
			rows2.Scan(&uid, &uname)
			if !idSet[uid] {
				opts = append(opts, instructorOption{ID: uid, Username: uname})
				idSet[uid] = true
			}
		}
		rows2.Close()
	}

	return opts
}

type instructorOption struct {
	ID       int64
	Username string
}

// CourseRunCreatePost handles the create form submission.
func CourseRunCreatePost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid form data."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new", http.StatusFound)
			return
		}

		title := r.FormValue("title")
		if title == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "Title is required."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new", http.StatusFound)
			return
		}

		semester := r.FormValue("semester")
		studyProgram := r.FormValue("study_program")
		courseLevel := r.FormValue("course_level")
		instructorIDStr := r.FormValue("instructor")
		status := r.FormValue("status")
		if status == "" {
			status = "active"
		}

		startDate := r.FormValue("start_date")
		endDate := r.FormValue("end_date")

		// Validate semester: format required unless status is demo.
		if status != "demo" && !semesterRe.MatchString(semester) {
			SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new", http.StatusFound)
			return
		}

		// Weeks.
		weeks := 12
		if wStr := r.FormValue("weeks"); wStr != "" {
			if n, err := strconv.Atoi(wStr); err == nil && n > 0 {
				weeks = n
			}
		}

		// Test date count.
		testDateCount := 6
		if tcStr := r.FormValue("test_date_count"); tcStr != "" {
			if n, err := strconv.Atoi(tcStr); err == nil && n > 0 {
				testDateCount = n
			}
		}

		// Excluded weeks.
		excludedWeeksJSON := "[]"
		if ewStr := r.FormValue("excluded_weeks"); ewStr != "" {
			var nums []int
			for _, p := range strings.Split(ewStr, ",") {
				p = strings.TrimSpace(p)
				if p == "" {
					continue
				}
				if n, err := strconv.Atoi(p); err == nil && n > 0 {
					nums = append(nums, n)
				}
			}
			if len(nums) > 0 {
				b, _ := json.Marshal(nums)
				excludedWeeksJSON = string(b)
			}
		}

		var instructorID *int64
		if instructorIDStr != "" {
			id, err := strconv.ParseInt(instructorIDStr, 10, 64)
			if err == nil && id > 0 {
				instructorID = &id
			}
		}

		var sem *string
		if semester != "" {
			sem = &semester
		}
		var sp *string
		if studyProgram != "" {
			sp = &studyProgram
		}
		var cl *string
		if courseLevel != "" {
			cl = &courseLevel
		}

		_, err := db.Exec(`
			INSERT INTO course_runs (course_id, title, semester, study_program, course_level, status, instructor_id, start_date, end_date, weeks, excluded_weeks, test_date_count)
			VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
			course.ID, title, sem, sp, cl, status, instructorID, startDate, endDate, weeks, excludedWeeksJSON, testDateCount)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("Could not create course run: %v", err)})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new", http.StatusFound)
	}
}

// CourseRunEdit shows the edit form for a specific run.
func CourseRunEdit(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		var run models.CourseRun
		var semester, studyProg, courseLvl sql.NullString
		var instrID sql.NullInt64
		var excludedJSON string
		err = db.QueryRow(`
			SELECT id, course_id, title, semester, study_program, course_level, status, instructor_id,
			       start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open
			FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(
			&run.ID, &run.CourseID, &run.Title,
			&semester, &studyProg, &courseLvl,
			&run.Status, &instrID,
			&run.StartDate, &run.EndDate, &run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		run.Semester = nullableToPtr(semester)
		run.StudyProgram = nullableToPtr(studyProg)
		run.CourseLevel = nullableToPtr(courseLvl)
		run.InstructorID = nullableInt64ToPtr(instrID)
		json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)

		instructors := instructorOptions(db, user, course.ID)
		var instructorName string
		if run.InstructorID != nil {
			var uname string
			db.QueryRow(`SELECT username FROM users WHERE id = ?`, *run.InstructorID).Scan(&uname)
			instructorName = uname
		}

		tmpl.Render(w, "courses/course_run_edit.html", PageData{
			User:         user,
			Course:       course,
			CourseUser:   cu,
			Flash:        flash,
			ActiveTab:    "instructor",
			Data: map[string]any{
				"Run":            run,
				"Instructors":    instructors,
				"InstructorName": instructorName,
			},
		})
	}
}

// CourseRunEditPost handles the edit form submission.
func CourseRunEditPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid form data."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit", http.StatusFound)
			return
		}

		title := r.FormValue("title")
		if title == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "Title is required."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit", http.StatusFound)
			return
		}

		semester := r.FormValue("semester")
		studyProgram := r.FormValue("study_program")
		courseLevel := r.FormValue("course_level")
		instructorIDStr := r.FormValue("instructor")
		status := r.FormValue("status")
		if status == "" {
			status = "active"
		}

		startDate := r.FormValue("start_date")
		endDate := r.FormValue("end_date")

		// Validate semester: format required unless status is demo.
		if status != "demo" && !semesterRe.MatchString(semester) {
			SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit", http.StatusFound)
			return
		}

		weeks := 12
		if wStr := r.FormValue("weeks"); wStr != "" {
			if n, err := strconv.Atoi(wStr); err == nil && n > 0 {
				weeks = n
			}
		}

		testDateCount := 6
		if tcStr := r.FormValue("test_date_count"); tcStr != "" {
			if n, err := strconv.Atoi(tcStr); err == nil && n > 0 {
				testDateCount = n
			}
		}

		excludedWeeksJSON := "[]"
		if ewStr := r.FormValue("excluded_weeks"); ewStr != "" {
			var nums []int
			for _, p := range strings.Split(ewStr, ",") {
				p = strings.TrimSpace(p)
				if p == "" {
					continue
				}
				if n, err := strconv.Atoi(p); err == nil && n > 0 {
					nums = append(nums, n)
				}
			}
			if len(nums) > 0 {
				b, _ := json.Marshal(nums)
				excludedWeeksJSON = string(b)
			}
		}

		var instructorID *int64
		if instructorIDStr != "" {
			id, err := strconv.ParseInt(instructorIDStr, 10, 64)
			if err == nil && id > 0 {
				instructorID = &id
			}
		}

		var sem *string
		if semester != "" {
			sem = &semester
		}
		var sp *string
		if studyProgram != "" {
			sp = &studyProgram
		}
		var cl *string
		if courseLevel != "" {
			cl = &courseLevel
		}

		_, err = db.Exec(`
			UPDATE course_runs SET title = ?, semester = ?, study_program = ?, course_level = ?, status = ?,
				instructor_id = ?, start_date = ?, end_date = ?, weeks = ?, excluded_weeks = ?, test_date_count = ?
			WHERE id = ? AND course_id = ?`,
			title, sem, sp, cl, status, instructorID, startDate, endDate, weeks, excludedWeeksJSON, testDateCount, runID, course.ID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("Could not update course run: %v", err)})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
	}
}

// RunTestDatesPage shows the test-dates page for a specific course run.
func RunTestDates(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		var run models.CourseRun
		var excludedJSON string
		var sem sql.NullString
		var sp sql.NullString
		var cl sql.NullString
		var iid sql.NullInt64
		err = db.QueryRow(`
			SELECT id, course_id, title, semester, study_program, course_level, status, instructor_id,
			       start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open
			FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(
			&run.ID, &run.CourseID, &run.Title,
			&sem, &sp, &cl,
			&run.Status, &iid,
			&run.StartDate, &run.EndDate, &run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
		run.Semester = nullableToPtr(sem)
		run.StudyProgram = nullableToPtr(sp)
		run.CourseLevel = nullableToPtr(cl)
		run.InstructorID = nullableInt64ToPtr(iid)

		// Load test dates with registration counts.
		type TestDateRow struct {
			TestDate          models.TestDate
			RegistrationCount int
		}
		var testDates []TestDateRow
		tdRows, err2 := db.Query(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, runID)
		if err2 == nil {
			defer tdRows.Close()
			for tdRows.Next() {
				var row TestDateRow
				tdRows.Scan(&row.TestDate.ID, &row.TestDate.CourseRunID, &row.TestDate.ScheduledAt, &row.TestDate.RegistrationDeadline)
				db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ?`, row.TestDate.ID).Scan(&row.RegistrationCount)
				testDates = append(testDates, row)
			}
		}

		tmpl.Render(w, "courses/run_test_dates.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":       run,
				"TestDates": testDates,
				"RunID":     runID,
				"Slug":      slug,
			},
		})
	}
}
