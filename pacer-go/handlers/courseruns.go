package handlers

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"regexp"
	"strconv"

	"pacer/models"
)

// semesterRegex validates the semester format: YYYY-SS or YYYY-WS.
var semesterRegex = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

// requireCourseAccess checks that the current user is an instructor for the course
// or has a staff role. Returns course and optional courseUser (nil if only staff).
func requireCourseAccess(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil
	}
	// Allow if instructor or staff
	if cu != nil && cu.IsInstructor {
		return course, cu
	}
	if user.IsStaff {
		return course, nil
	}
	http.Error(w, "forbidden", http.StatusForbidden)
	return nil, nil
}

// loadCourseRun loads a full CourseRun from the DB.
func loadCourseRun(db *sql.DB, runID, courseID int64) (*models.CourseRun, error) {
	var cr models.CourseRun
	var sem, sp, cl sql.NullString
	var instID sql.NullInt64
	var status string
	var excludedJSON string
	err := db.QueryRow(`
		SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks,
		       test_date_count, enrollment_open, semester, study_program,
		       course_level, instructor_id, status
		FROM course_runs WHERE id = ? AND course_id = ?`, runID, courseID).Scan(
		&cr.ID, &cr.CourseID, &cr.Title, &cr.StartDate, &cr.EndDate,
		&cr.Weeks, &excludedJSON, &cr.TestDateCount, &cr.EnrollmentOpen,
		&sem, &sp, &cl, &instID, &status,
	)
	if err != nil {
		return nil, err
	}
	if sem.Valid {
		cr.Semester = &sem.String
	}
	if sp.Valid {
		cr.StudyProgram = &sp.String
	}
	if cl.Valid {
		cr.CourseLevel = &cl.String
	}
	if instID.Valid {
		cr.InstructorID = &instID.Int64
	}
	cr.Status = status
	json.Unmarshal([]byte(excludedJSON), &cr.ExcludedWeeks)
	return &cr, nil
}

// fetchInstructorCandidates returns all eligible users for the instructor dropdown:
// staff users + course instructors + currently assigned instructor (if any).
func fetchInstructorCandidates(db *sql.DB, courseID int64, currentInstructorID *int64) ([]models.User, error) {
	queries := []string{
		`SELECT id, email, username, password, first_name, last_name,
		        is_staff, is_superuser, is_active, date_joined
		 FROM users WHERE is_staff = 1`,
	}

	args := []interface{}{}

	// Course instructors
	queries = append(queries, `SELECT u.id, u.email, u.username, u.password, u.first_name, u.last_name,
		                        u.is_staff, u.is_superuser, u.is_active, u.date_joined
		                 FROM users u
		                 JOIN course_users cu ON cu.user_id = u.id
		                 WHERE cu.course_id = ? AND cu.is_instructor = 1`)
	args = append(args, courseID)

	// Always include the currently assigned instructor (if any)
	if currentInstructorID != nil && *currentInstructorID > 0 {
		queries = append(queries, fmt.Sprintf(`SELECT id, email, username, password, first_name, last_name,
		                            is_staff, is_superuser, is_active, date_joined
		                     FROM users WHERE id = %d`, *currentInstructorID))
	}

	query := queries[0]
	for _, q := range queries[1:] {
		query += " UNION " + q
	}
	query += " ORDER BY username ASC"

	rows, err := db.Query(query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var users []models.User
	for rows.Next() {
		var u models.User
		if err := rows.Scan(&u.ID, &u.Email, &u.Username, &u.Password,
			&u.FirstName, &u.LastName, &u.IsStaff, &u.IsSuperuser,
			&u.IsActive, &u.DateJoined); err != nil {
			continue
		}
		users = append(users, u)
	}
	return users, rows.Err()
}

// courseRunUsername returns the display name for an instructor given their ID.
func courseRunUsername(db *sql.DB, userID int64) string {
	var username string
	err := db.QueryRow(`SELECT username FROM users WHERE id = ?`, userID).Scan(&username)
	if err != nil || username == "" {
		var firstName, lastName string
		db.QueryRow(`SELECT first_name, last_name FROM users WHERE id = ?`, userID).Scan(&firstName, &lastName)
		if firstName != "" || lastName != "" {
			return firstName + " " + lastName
		}
		var email string
		db.QueryRow(`SELECT email FROM users WHERE id = ?`, userID).Scan(&email)
		return email
	}
	return username
}

// CourseRunList shows the sortable/filterable course-run list table.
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

		// Build query with filters
		query := `SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date, cr.weeks, cr.excluded_weeks,
		                cr.test_date_count, cr.enrollment_open, cr.semester, cr.study_program,
		                cr.course_level, cr.instructor_id, cr.status
		          FROM course_runs cr
		          WHERE cr.course_id = ?`
		args := []interface{}{course.ID}

		if statusFilter != "" && statusFilter != "all" {
			query += " AND cr.status = ?"
			args = append(args, statusFilter)
		}

		if scopeFilter == "mine" {
			query += " AND cr.instructor_id = ?"
			args = append(args, user.ID)
		}

		// Sort: semester DESC (NULL last), study_program ASC, course_level ASC
		query += ` ORDER BY CASE WHEN cr.semester IS NULL THEN 1 ELSE 0 END,
		                COALESCE(cr.semester, '') DESC,
		                COALESCE(cr.study_program, '') ASC,
		                COALESCE(cr.course_level, '') ASC`

		rows, err := db.Query(query, args...)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type RunListRow struct {
			Run             models.CourseRun
			InstructorName  string
			TestDateCount   int
			EnrollmentCount int
		}
		var runItems []RunListRow

		for rows.Next() {
			var item RunListRow
			var sem, sp, cl sql.NullString
			var instID sql.NullInt64
			var status string
			var excludedJSON string

			if err := rows.Scan(
				&item.Run.ID, &item.Run.CourseID, &item.Run.Title,
				&item.Run.StartDate, &item.Run.EndDate,
				&item.Run.Weeks, &excludedJSON, &item.Run.TestDateCount, &item.Run.EnrollmentOpen,
				&sem, &sp, &cl, &instID, &status,
			); err != nil {
				continue
			}

			if sem.Valid {
				item.Run.Semester = &sem.String
			}
			if sp.Valid {
				item.Run.StudyProgram = &sp.String
			}
			if cl.Valid {
				item.Run.CourseLevel = &cl.String
			}
			if instID.Valid {
				item.Run.InstructorID = &instID.Int64
				item.InstructorName = courseRunUsername(db, instID.Int64)
			}
			item.Run.Status = status

			// Test date count
			db.QueryRow(`SELECT COUNT(*) FROM test_dates WHERE course_run_id = ?`, item.Run.ID).Scan(&item.TestDateCount)

			// Enrollment count (all enrollments; spec says 004 will narrow this later)
			db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ?`, item.Run.ID).Scan(&item.EnrollmentCount)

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
				"StatusFilter":  statusFilter,
				"ScopeFilter":   scopeFilter,
			},
		})
	}
}

// CourseRunCreate handles GET (show form) and POST (create run).
func CourseRunCreate(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		log.Printf("[CourseRunCreate] method=%s slug=%s", r.Method, slug)

		if r.Method == http.MethodPost {
			if err := r.ParseForm(); err != nil {
				http.Error(w, "bad request", http.StatusBadRequest)
				return
			}

			title := r.FormValue("title")
			semester := r.FormValue("semester")
			studyProgram := r.FormValue("study_program")
			courseLevel := r.FormValue("course_level")
			instructorStr := r.FormValue("instructor")
			status := r.FormValue("status")
			startDate := r.FormValue("start_date")
			endDate := r.FormValue("end_date")

			if status == "" {
				status = "active"
			}

			// Build run from form values for re-rendering on error
			formRun := &models.CourseRun{
				Title:     title,
				StartDate: startDate,
				EndDate:   endDate,
				Status:    status,
			}
			if semester != "" {
				formRun.Semester = &semester
			}
			if studyProgram != "" {
				formRun.StudyProgram = &studyProgram
			}
			if courseLevel != "" {
				formRun.CourseLevel = &courseLevel
			}
			if instructorStr != "" {
				id, err := strconv.ParseInt(instructorStr, 10, 64)
				if err == nil && id > 0 {
					formRun.InstructorID = &id
				}
			}

			if title == "" {
				SetFlash(w, FlashMessage{Type: "error", Message: "Title is required."})
				courseRunRenderCreateForm(db, tmpl, w, r, course, cu, formRun, slug)
				return
			}

			// Validate semester format (unless Demo)
			if status != "demo" && semester != "" && !semesterRegex.MatchString(semester) {
				SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
				courseRunRenderCreateForm(db, tmpl, w, r, course, cu, formRun, slug)
				return
			}

			var semPtr *string
			if semester != "" {
				semPtr = &semester
			}
			var spPtr *string
			if studyProgram != "" {
				spPtr = &studyProgram
			}
			var clPtr *string
			if courseLevel != "" {
				clPtr = &courseLevel
			}

			var instID *int64
			if instructorStr != "" {
				id, err := strconv.ParseInt(instructorStr, 10, 64)
				if err == nil && id > 0 {
					instID = &id
				}
			}

			result, err := db.Exec(`
				INSERT INTO course_runs (course_id, title, start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open,
				                         semester, study_program, course_level, instructor_id, status)
				VALUES (?, ?, ?, ?, 12, '[]', 6, 1, ?, ?, ?, ?, ?)`,
				course.ID, title, startDate, endDate, semPtr, spPtr, clPtr, instID, status)
			if err != nil {
				SetFlash(w, FlashMessage{Type: "error", Message: "Could not create course run."})
				courseRunRenderCreateForm(db, tmpl, w, r, course, cu, formRun, slug)
				return
			}

			_, _ = result.LastInsertId()
			SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/", slug), http.StatusSeeOther)
			return
		}

		courseRunRenderCreateForm(db, tmpl, w, r, course, cu, nil, slug)
	}
}

func courseRunRenderCreateForm(db *sql.DB, tmpl TemplateRenderer, w http.ResponseWriter, r *http.Request, course *models.Course, cu *models.CourseUser, run *models.CourseRun, slug string) {
	user := MustGetUser(r)
	flash := ConsumeFlash(w, r)

	candidates, _ := fetchInstructorCandidates(db, course.ID, nil)

	runToRender := run
	if runToRender == nil {
		runToRender = &models.CourseRun{Status: "active"}
	}

	tmpl.Render(w, "courses/courserun_form.html", PageData{
		User:       user,
		Course:     course,
		CourseUser: cu,
		Flash:      flash,
		ActiveTab:  "instructor",
		Data: map[string]any{
			"Run":             runToRender,
			"Instructors":     candidates,
			"IsCreate":        true,
			"StudyPrograms":   []string{"BIF", "BWI"},
			"CourseLevels":    []string{"PRO-1", "PRO-2"},
		},
	})
}

// CourseRunEdit handles GET (show form with data) and POST (update run).
func CourseRunEdit(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		if r.Method == http.MethodPost {
			if err := r.ParseForm(); err != nil {
				http.Error(w, "bad request", http.StatusBadRequest)
				return
			}

			title := r.FormValue("title")
			semester := r.FormValue("semester")
			studyProgram := r.FormValue("study_program")
			courseLevel := r.FormValue("course_level")
			instructorStr := r.FormValue("instructor")
			status := r.FormValue("status")
			startDate := r.FormValue("start_date")
			endDate := r.FormValue("end_date")

			// Update run with form values for re-rendering on error
			run.Title = title
			run.StartDate = startDate
			run.EndDate = endDate
			if semester != "" {
				run.Semester = &semester
			} else {
				run.Semester = nil
			}
			if studyProgram != "" {
				run.StudyProgram = &studyProgram
			} else {
				run.StudyProgram = nil
			}
			if courseLevel != "" {
				run.CourseLevel = &courseLevel
			} else {
				run.CourseLevel = nil
			}
			if instructorStr != "" {
				id, err := strconv.ParseInt(instructorStr, 10, 64)
				if err == nil && id > 0 {
					run.InstructorID = &id
				} else {
					run.InstructorID = nil
				}
			} else {
				run.InstructorID = nil
			}

			if title == "" {
				SetFlash(w, FlashMessage{Type: "error", Message: "Title is required."})
				courseRunRenderEditForm(db, tmpl, w, r, course, cu, run, slug)
				return
			}

			// Validate semester format (unless Demo)
			if status != "demo" && semester != "" && !semesterRegex.MatchString(semester) {
				SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
				courseRunRenderEditForm(db, tmpl, w, r, course, cu, run, slug)
				return
			}

			var semPtr *string
			if semester != "" {
				semPtr = &semester
			}
			var spPtr *string
			if studyProgram != "" {
				spPtr = &studyProgram
			}
			var clPtr *string
			if courseLevel != "" {
				clPtr = &courseLevel
			}

			var instID *int64
			if instructorStr != "" {
				id, err := strconv.ParseInt(instructorStr, 10, 64)
				if err == nil && id > 0 {
					instID = &id
				}
			}

			_, err := db.Exec(`
				UPDATE course_runs SET title = ?, start_date = ?, end_date = ?,
				                       semester = ?, study_program = ?, course_level = ?,
				                       instructor_id = ?, status = ?
				WHERE id = ? AND course_id = ?`,
				title, startDate, endDate, semPtr, spPtr, clPtr, instID, status, runID, course.ID)
			if err != nil {
				SetFlash(w, FlashMessage{Type: "error", Message: "Could not update course run."})
				courseRunRenderEditForm(db, tmpl, w, r, course, cu, run, slug)
				return
			}

			SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/", slug), http.StatusSeeOther)
			return
		}

		courseRunRenderEditForm(db, tmpl, w, r, course, cu, run, slug)
	}
}

func courseRunRenderEditForm(db *sql.DB, tmpl TemplateRenderer, w http.ResponseWriter, r *http.Request, course *models.Course, cu *models.CourseUser, run *models.CourseRun, slug string) {
	user := MustGetUser(r)
	flash := ConsumeFlash(w, r)

	candidates, _ := fetchInstructorCandidates(db, course.ID, run.InstructorID)

	tmpl.Render(w, "courses/courserun_form.html", PageData{
		User:       user,
		Course:     course,
		CourseUser: cu,
		Flash:      flash,
		ActiveTab:  "instructor",
		Data: map[string]any{
			"Run":             run,
			"Instructors":     candidates,
			"IsCreate":        false,
			"StudyPrograms":   []string{"BIF", "BWI"},
			"CourseLevels":    []string{"PRO-1", "PRO-2"},
		},
	})
}

// courseRunTestDates shows a run's test dates with actions for recording results, exporting, and generating.
// CourseRunTestDates shows a run's test dates with actions for recording results, exporting, and generating.
func CourseRunTestDates(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		type TestDateRow struct {
			TestDate          models.TestDate
			RegistrationCount int
			ResultCount       int
		}

		tdRows, err := db.Query(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer tdRows.Close()

		var testDates []TestDateRow
		for tdRows.Next() {
			var td TestDateRow
			tdRows.Scan(&td.TestDate.ID, &td.TestDate.CourseRunID, &td.TestDate.ScheduledAt, &td.TestDate.RegistrationDeadline)
			db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ?`, td.TestDate.ID).Scan(&td.RegistrationCount)
			db.QueryRow(`SELECT COUNT(*) FROM test_results tr JOIN test_registrations treg ON treg.id = tr.test_registration_id WHERE treg.test_date_id = ?`, td.TestDate.ID).Scan(&td.ResultCount)
			testDates = append(testDates, td)
		}

		tmpl.Render(w, "courses/course_run_test_dates.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":        run,
				"TestDates":  testDates,
			},
		})
	}
}
