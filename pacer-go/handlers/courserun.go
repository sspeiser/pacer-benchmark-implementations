package handlers

import (
	"database/sql"
	"encoding/json"
	"net/http"
	"regexp"
	"strconv"

	"pacer/models"
)

// ManageCourseRuns shows the course runs list with filters.
func ManageCourseRuns(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}

		// Get form values for filters (GET method from list page)
		statusFilter := r.FormValue("status")
		scope := r.FormValue("scope")
		// Default to showing all runs with no status filter
		if statusFilter == "" {
			statusFilter = "all"
		}
		if scope == "" {
			scope = "all"
		}

		// Build query with optional status filter and scope
		query := `SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date, weeks, excluded_weeks,
		           test_date_count, enrollment_open, semester, study_program, course_level,
		           assigned_instructor_id, status,
		           u.username AS instructor_username
		FROM course_runs cr
		LEFT JOIN users u ON u.id = cr.assigned_instructor_id
		WHERE cr.course_id = ?`
		args := []interface{}{course.ID}

		if statusFilter != "" && statusFilter != "all" {
			query += ` AND cr.status = ?`
			args = append(args, statusFilter)
		}
		if scope == "mine" {
			query += ` AND cr.assigned_instructor_id = ?`
			args = append(args, user.ID)
		}

		// Sort: semester descending (NULL last), study_program ascending, course_level ascending
		query += ` ORDER BY
			CASE WHEN cr.semester IS NULL THEN 1 ELSE 0 END,
			cr.semester DESC,
			cr.study_program ASC,
			cr.course_level ASC`

		rows, err := db.Query(query, args...)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type RunRow struct {
			Run             models.CourseRun
			InstructorName  string
			EnrollmentCount int
			TestDateCount   int
			HasSemester     bool
			HasStudyProgram bool
			HasCourseLevel  bool
			HasInstructor   bool
		}
		var runRows []RunRow

		for rows.Next() {
			var row RunRow
			var excludedJSON, instructorUsername sql.NullString
			if err := rows.Scan(
				&row.Run.ID, &row.Run.CourseID, &row.Run.Title, &row.Run.StartDate, &row.Run.EndDate,
				&row.Run.Weeks, &excludedJSON, &row.Run.TestDateCount, &row.Run.EnrollmentOpen,
				&row.Run.Semester, &row.Run.StudyProgram, &row.Run.CourseLevel,
				&row.Run.AssignedInstructorID, &row.Run.Status,
				&instructorUsername,
			); err != nil {
				continue
			}
			if excludedJSON.Valid {
				json.Unmarshal([]byte(excludedJSON.String), &row.Run.ExcludedWeeks)
			}
			if instructorUsername.Valid {
				row.InstructorName = instructorUsername.String
				row.HasInstructor = true
			}
			row.HasSemester = row.Run.Semester != nil && *row.Run.Semester != ""
			row.HasStudyProgram = row.Run.StudyProgram != nil && *row.Run.StudyProgram != ""
			row.HasCourseLevel = row.Run.CourseLevel != nil && *row.Run.CourseLevel != ""

			db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ?`, row.Run.ID).Scan(&row.EnrollmentCount)
			db.QueryRow(`SELECT COUNT(*) FROM test_dates WHERE course_run_id = ?`, row.Run.ID).Scan(&row.TestDateCount)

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

// CourseRunCreateForm shows the course-run creation form.
func CourseRunCreateForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}

		instructors, err := loadRunInstructorCandidates(db, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		_ = user // used implicitly via MustGetUser for auth check

		tmpl.Render(w, "courses/course_run_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Instructors": instructors,
				"IsCreate":    true,
				"Run": models.CourseRun{
					Weeks:         12,
					TestDateCount: 6,
					Status:        "active",
				},
			},
		})
	}
}

// CourseRunCreatePost saves a new course run.
func CourseRunCreatePost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")

		if err := requireInstructorOrStaffCheck(w, r, db, slug); err != nil {
			return
		}

		course := loadCourseBySlug(db, slug)
		if course == nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		title := r.FormValue("title")
		semester := r.FormValue("semester")
		studyProgram := r.FormValue("study_program")
		courseLevel := r.FormValue("course_level")
		instructorIDStr := r.FormValue("instructor")
		status := r.FormValue("status")
		startDate := r.FormValue("start_date")
		endDate := r.FormValue("end_date")
		weeksStr := r.FormValue("weeks")
		excludedWeeks := "[]"
		testDateCountStr := r.FormValue("test_date_count")

		if status == "" {
			status = "active"
		}

		// Validate semester format for non-demo runs only when status is not demo
		semPattern := regexp.MustCompile(`^\d{4}-(SS|WS)$`)
		if semester != "" && !semPattern.MatchString(semester) && status != "demo" {
			SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new/", http.StatusFound)
			return
		}

		weeks := 12
		if weeksStr != "" {
			if wk, err := strconv.Atoi(weeksStr); err == nil && wk > 0 {
				weeks = wk
			}
		}
		testDateCount := 6
		if testDateCountStr != "" {
			if t, err := strconv.Atoi(testDateCountStr); err == nil && t > 0 {
				testDateCount = t
			}
		}

		var instID interface{}
		if instructorIDStr != "" {
			if id, err := strconv.ParseInt(instructorIDStr, 10, 64); err == nil {
				instID = id
			} else {
				instID = nil
			}
		} else {
			instID = nil
		}

		_, execErr := db.Exec(`INSERT INTO course_runs (course_id, title, start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open, semester, study_program, course_level, assigned_instructor_id, status)
		VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)`,
			course.ID, title, startDate, endDate, weeks, excludedWeeks, testDateCount,
			sqNullStr(semester), sqNullStr(studyProgram), sqNullStr(courseLevel),
			instID, status,
		)
		if execErr != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not create course run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new/", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/", http.StatusFound)
	}
}

// CourseRunEditForm shows the course-run edit form.
func CourseRunEditForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}

		var run models.CourseRun
		var excludedJSON string
		err := db.QueryRow(`SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks,
			test_date_count, enrollment_open, semester, study_program, course_level,
			assigned_instructor_id, status
			FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(
			&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.EndDate,
			&run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
			&run.Semester, &run.StudyProgram, &run.CourseLevel,
			&run.AssignedInstructorID, &run.Status,
		)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)

		instructors, err := loadRunInstructorCandidates(db, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		_ = user

		tmpl.Render(w, "courses/course_run_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Instructors": instructors,
				"IsCreate":    false,
				"Run":         run,
			},
		})
	}
}

// CourseRunEditPost updates a course run.
func CourseRunEditPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		if err := requireInstructorOrStaffCheck(w, r, db, slug); err != nil {
			return
		}

		course := loadCourseBySlug(db, slug)
		if course == nil {
			http.NotFound(w, r)
			return
		}

		// Verify run belongs to course
		var existingStatus string
		err := db.QueryRow(`SELECT status FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(&existingStatus)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		_ = existingStatus

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		title := r.FormValue("title")
		semester := r.FormValue("semester")
		studyProgram := r.FormValue("study_program")
		courseLevel := r.FormValue("course_level")
		instructorIDStr := r.FormValue("instructor")
		status := r.FormValue("status")
		startDate := r.FormValue("start_date")
		endDate := r.FormValue("end_date")
		weeksStr := r.FormValue("weeks")
		testDateCountStr := r.FormValue("test_date_count")

		// Validate semester format for non-demo runs
		semPattern := regexp.MustCompile(`^\d{4}-(SS|WS)$`)
		if semester != "" && !semPattern.MatchString(semester) && status != "demo" {
			SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/edit/"+runIDStr+"/", http.StatusFound)
			return
		}

		weeks := 12
		if weeksStr != "" {
			if wk, err := strconv.Atoi(weeksStr); err == nil && wk > 0 {
				weeks = wk
			}
		}
		testDateCount := 6
		if testDateCountStr != "" {
			if t, err := strconv.Atoi(testDateCountStr); err == nil && t > 0 {
				testDateCount = t
			}
		}

		var instID interface{}
		if instructorIDStr != "" {
			if id, parseErr := strconv.ParseInt(instructorIDStr, 10, 64); parseErr == nil {
				instID = id
			} else {
				instID = nil
			}
		} else {
			instID = nil
		}

		_, execErr := db.Exec(`UPDATE course_runs SET title = ?, start_date = ?, end_date = ?, weeks = ?, test_date_count = ?, semester = ?, study_program = ?, course_level = ?, assigned_instructor_id = ?, status = ? WHERE id = ?`,
			title, startDate, endDate, weeks, testDateCount,
			sqNullStr(semester), sqNullStr(studyProgram), sqNullStr(courseLevel),
			instID, status, runID)
		if execErr != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not update course run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/edit/"+runIDStr+"/", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/", http.StatusFound)
	}
}

// CourseRunTestDates shows the test dates page for a specific course run.
func CourseRunTestDates(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}

		var run models.CourseRun
		err := db.QueryRow(`SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks,
			test_date_count, enrollment_open, semester, study_program, course_level,
			assigned_instructor_id, status
			FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(
			&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.EndDate,
			&run.Weeks, new(string), &run.TestDateCount, &run.EnrollmentOpen,
			&run.Semester, &run.StudyProgram, &run.CourseLevel,
			&run.AssignedInstructorID, &run.Status,
		)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Load test dates for this run with registration/results info
		type TestDateRow struct {
			TestDate          models.TestDate
			RegistrationCount int
		}
		tdRows, _ := db.Query(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, runID)
		var testDates []TestDateRow
		if tdRows != nil {
			for tdRows.Next() {
				var td TestDateRow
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
			},
		})
	}
}

// loadRunInstructorCandidates returns all eligible users to be assigned as run supervisor.
// Candidates = all staff users + all instructors of the course.
func loadRunInstructorCandidates(db *sql.DB, courseID int64) ([]models.User, error) {
	rows, err := db.Query(`
		SELECT u.id, u.email, u.username, u.first_name, u.last_name,
		       u.password, u.is_staff, u.is_superuser, u.is_active, u.date_joined
		FROM users u
		WHERE (u.is_staff = 1)
		   OR (u.id IN SELECT cu.user_id FROM course_users cu WHERE cu.course_id = ? AND cu.is_instructor = 1)
		ORDER BY u.username ASC`, courseID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var users []models.User
	for rows.Next() {
		var u models.User
		rows.Scan(&u.ID, &u.Email, &u.Username, &u.FirstName, &u.LastName,
			&u.Password, &u.IsStaff, &u.IsSuperuser, &u.IsActive, &u.DateJoined)
		users = append(users, u)
	}
	return users, rows.Err()
}

// requireInstructorOrStaff checks that the current user is either an instructor for the course or a staff user.
func requireInstructorOrStaff(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil
	}
	// Allow if user is staff OR instructor for this course
	if cu != nil && cu.IsInstructor {
		return course, cu
	}
	if user.IsStaff {
		return course, cu
	}
	http.Error(w, "forbidden", http.StatusForbidden)
	return nil, nil
}

// requireInstructorOrStaffCheck performs the check without returning course/cu.
func requireInstructorOrStaffCheck(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) error {
	_, _ = requireInstructorOrStaff(w, r, db, slug) // just do the auth check
	return nil
}

// loadCourseBySlug loads a course by its slug.
func loadCourseBySlug(db *sql.DB, slug string) *models.Course {
	var c models.Course
	err := db.QueryRow(`SELECT id, title, description, slug, sprint_course_runs, normal_course_runs, marathon_course_runs,
		created_at, updated_at FROM courses WHERE slug = ?`, slug).Scan(
		&c.ID, &c.Title, &c.Description, &c.Slug,
		&c.SprintCourseRuns, &c.NormalCourseRuns, &c.MarathonCourseRuns,
		&c.CreatedAt, &c.UpdatedAt)
	if err != nil {
		return nil
	}
	return &c
}

func sqNullStr(s string) interface{} {
	if s == "" {
		return nil
	}
	return s
}
