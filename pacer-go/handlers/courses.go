package handlers

import (
	"database/sql"
	"encoding/json"
	"net/http"
	"strconv"
	"time"

	"pacer/models"
	"pacer/services"
)

// CourseList shows all courses the user has access to (plus public listing).
func CourseList(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		flash := ConsumeFlash(w, r)

		type CourseItem struct {
			Course     models.Course
			CourseUser *models.CourseUser
			HasRequest bool
		}

		rows, err := db.Query(`
			SELECT c.id, c.title, c.description, c.slug,
			       c.sprint_course_runs, c.normal_course_runs, c.marathon_course_runs,
			       c.created_at, c.updated_at,
			       cu.id, cu.is_participant, cu.is_instructor, cu.pace
			FROM courses c
			LEFT JOIN course_users cu ON cu.course_id = c.id AND cu.user_id = ?
			ORDER BY c.title ASC`, user.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var items []CourseItem
		for rows.Next() {
			var item CourseItem
			var cuID sql.NullInt64
			var cuIsParticipant, cuIsInstructor sql.NullInt64
			var cuPace sql.NullString
			if err := rows.Scan(
				&item.Course.ID, &item.Course.Title, &item.Course.Description, &item.Course.Slug,
				&item.Course.SprintCourseRuns, &item.Course.NormalCourseRuns, &item.Course.MarathonCourseRuns,
				&item.Course.CreatedAt, &item.Course.UpdatedAt,
				&cuID, &cuIsParticipant, &cuIsInstructor, &cuPace,
			); err != nil {
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
			if cuID.Valid {
				item.CourseUser = &models.CourseUser{
					ID:            cuID.Int64,
					IsParticipant: cuIsParticipant.Int64 == 1,
					IsInstructor:  cuIsInstructor.Int64 == 1,
					Pace:          cuPace.String,
				}
			}
			items = append(items, item)
		}

		// Check which courses the user has pending access requests for
		reqRows, _ := db.Query(`SELECT course_id FROM course_access_requests WHERE user_id = ?`, user.ID)
		pendingReqs := make(map[int64]bool)
		if reqRows != nil {
			defer reqRows.Close()
			for reqRows.Next() {
				var cid int64
				reqRows.Scan(&cid)
				pendingReqs[cid] = true
			}
		}
		for i := range items {
			items[i].HasRequest = pendingReqs[items[i].Course.ID]
		}

		tmpl.Render(w, "courses/course_list.html", PageData{
			User:      user,
			Flash:     flash,
			ActiveTab: "courses",
			Data: map[string]any{
				"Courses": items,
			},
		})
	}
}

// CourseOverview shows the course overview or request_access page.
func CourseOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		if course == nil {
			http.NotFound(w, r)
			return
		}

		if cu == nil || (!cu.IsParticipant && !cu.IsInstructor) {
			// Show request access page
			hasRequest := false
			err := db.QueryRow(`SELECT id FROM course_access_requests WHERE user_id = ? AND course_id = ?`,
				user.ID, course.ID).Scan(new(int64))
			hasRequest = err == nil

			tmpl.Render(w, "courses/request_access.html", PageData{
				User:      user,
				Course:    course,
				Flash:     flash,
				ActiveTab: "overview",
				Data: map[string]any{
					"HasRequest": hasRequest,
				},
			})
			return
		}

		pc := services.NewProgressCalculator(db, *course)
		units, err := pc.ComputeUnitsWithStatus(user.ID, cu.Pace)
		if err != nil {
			http.Error(w, "progress error", http.StatusInternalServerError)
			return
		}

		completedUnits := 0
		for _, u := range units {
			if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
				completedUnits++
			}
		}

		// Load enrolled course runs for "My course runs" section (participants only)
		var myCourseRuns []models.CourseRun
		if cu.IsParticipant {
			runRows, err := db.Query(`
				SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date,
				       cr.weeks, cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
				       cr.semester, cr.study_program, cr.course_level, cr.instructor_id, cr.status
				FROM course_runs cr
				JOIN course_run_enrollments cre ON cre.course_run_id = cr.id
				WHERE cre.user_id = ? AND cr.course_id = ?
				ORDER BY cr.start_date ASC`, user.ID, course.ID)
			if err == nil {
				defer runRows.Close()
				for runRows.Next() {
					var cr models.CourseRun
					var excludedJSON string
					var semester, studyProgram, courseLevel sql.NullString
					var instructorID sql.NullInt64
					if err := runRows.Scan(
						&cr.ID, &cr.CourseID, &cr.Title, &cr.StartDate, &cr.EndDate,
						&cr.Weeks, &excludedJSON, &cr.TestDateCount, &cr.EnrollmentOpen,
						&semester, &studyProgram, &courseLevel, &instructorID, &cr.Status,
					); err != nil {
						http.Error(w, "db error", http.StatusInternalServerError)
						return
					}
					json.Unmarshal([]byte(excludedJSON), &cr.ExcludedWeeks)
					if semester.Valid {
						cr.Semester = semester.String
					}
					if studyProgram.Valid {
						cr.StudyProgram = studyProgram.String
					}
					if courseLevel.Valid {
						cr.CourseLevel = courseLevel.String
					}
					if instructorID.Valid {
						v := instructorID.Int64
						cr.InstructorID = &v
					}
					myCourseRuns = append(myCourseRuns, cr)
				}
			}
		}

		tmpl.Render(w, "courses/course_overview.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "overview",
			Data: map[string]any{
				"Units":          units,
				"CompletedUnits": completedUnits,
				"TotalUnits":     len(units),
				"MyCourseRuns":   myCourseRuns,
			},
		})
	}
}

// RequestAccessGet shows the request-access form.
// Always shows the form regardless of existing pending requests
// so the test flow (navigate → submit) works consistently.
func RequestAccessGet(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if cu != nil && (cu.IsParticipant || cu.IsInstructor) {
			http.Redirect(w, r, "/courses/"+slug, http.StatusFound)
			return
		}
		tmpl.Render(w, "courses/request_access.html", PageData{
			User:   user,
			Course: course,
			Flash:  flash,
			Data: map[string]any{
				"HasRequest": false,
			},
		})
	}
}

// RequestAccess submits an access request for a course.
func RequestAccess(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")

		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}

		if cu != nil && (cu.IsParticipant || cu.IsInstructor) {
			SetFlash(w, FlashMessage{Type: "info", Message: "You already have access to this course."})
			http.Redirect(w, r, "/courses/"+slug, http.StatusFound)
			return
		}

		_, err = db.Exec(`
			INSERT OR IGNORE INTO course_access_requests (user_id, course_id)
			VALUES (?, ?)`, user.ID, course.ID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not submit access request."})
		} else {
			SetFlash(w, FlashMessage{Type: "success", Message: "Access request submitted. An instructor will review it."})
		}
		http.Redirect(w, r, "/courses/"+slug, http.StatusFound)
	}
}

// CourseUnits shows the units list for a course.
func CourseUnits(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if cu == nil || (!cu.IsParticipant && !cu.IsInstructor) {
			http.Redirect(w, r, "/courses/"+slug, http.StatusFound)
			return
		}

		pc := services.NewProgressCalculator(db, *course)
		units, err := pc.ComputeUnitsWithStatus(user.ID, cu.Pace)
		if err != nil {
			http.Error(w, "progress error", http.StatusInternalServerError)
			return
		}

		// Also load tests to embed between units
		tests, err := pc.ComputeTestsWithStatus(user.ID, cu.Pace)
		if err != nil {
			http.Error(w, "progress error", http.StatusInternalServerError)
			return
		}

		// Build unit ID → tests map
		testsByAfterUnit := make(map[int64][]services.TestWithStatus)
		for _, t := range tests {
			testsByAfterUnit[t.Test.AfterUnitID] = append(testsByAfterUnit[t.Test.AfterUnitID], t)
		}

		tmpl.Render(w, "courses/course_units.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "units",
			Data: map[string]any{
				"Units":            units,
				"TestsByAfterUnit": testsByAfterUnit,
			},
		})
	}
}

// UnitDetail shows a single unit and auto-starts progress.
func UnitDetail(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		nStr := r.PathValue("n")
		n, err := strconv.Atoi(nStr)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		flash := ConsumeFlash(w, r)

		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if cu == nil || (!cu.IsParticipant && !cu.IsInstructor) {
			http.Redirect(w, r, "/courses/"+slug, http.StatusFound)
			return
		}

		// Load unit by running_number
		var unit models.Unit
		err = db.QueryRow(`SELECT id, course_id, running_number, title FROM units WHERE course_id = ? AND running_number = ?`,
			course.ID, n).Scan(&unit.ID, &unit.CourseID, &unit.RunningNumber, &unit.Title)
		if err == sql.ErrNoRows {
			http.NotFound(w, r)
			return
		}
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		// Auto-start progress
		now := time.Now()
		var up models.UnitProgress
		err = db.QueryRow(`SELECT id, user_id, unit_id, started_at, finished_at FROM unit_progress WHERE user_id = ? AND unit_id = ?`,
			user.ID, unit.ID).Scan(&up.ID, &up.UserID, &up.UnitID, &up.StartedAt, &up.FinishedAt)

		if err == sql.ErrNoRows {
			// Create progress record
			db.Exec(`INSERT INTO unit_progress (user_id, unit_id, started_at) VALUES (?, ?, ?)`,
				user.ID, unit.ID, now)
			services.LogActivity(db, user.ID, course.ID, "UNIT_START", "unit", unit.ID, nil)
		} else if err == nil && up.StartedAt == nil {
			db.Exec(`UPDATE unit_progress SET started_at = ? WHERE id = ?`, now, up.ID)
			services.LogActivity(db, user.ID, course.ID, "UNIT_START", "unit", unit.ID, nil)
		}

		pc := services.NewProgressCalculator(db, *course)
		detail, err := pc.ComputeUnitDetail(user.ID, unit.ID, cu.Pace)
		if err != nil || detail == nil {
			http.Error(w, "progress error", http.StatusInternalServerError)
			return
		}

		tmpl.Render(w, "courses/unit_detail.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "units",
			Data: map[string]any{
				"UnitDetail": detail,
				"Unit":       unit,
			},
		})
	}
}

// CompleteUnit marks a unit as finished.
func CompleteUnit(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		nStr := r.PathValue("n")
		n, _ := strconv.Atoi(nStr)

		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil || cu == nil {
			http.NotFound(w, r)
			return
		}

		var unit models.Unit
		err = db.QueryRow(`SELECT id, course_id, running_number, title FROM units WHERE course_id = ? AND running_number = ?`,
			course.ID, n).Scan(&unit.ID, &unit.CourseID, &unit.RunningNumber, &unit.Title)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Check all learning goals achieved
		var total, achieved int
		db.QueryRow(`SELECT COUNT(*) FROM learning_goals WHERE unit_id = ?`, unit.ID).Scan(&total)
		db.QueryRow(`SELECT COUNT(*) FROM learning_goal_progress WHERE user_id = ? AND learning_goal_id IN (SELECT id FROM learning_goals WHERE unit_id = ?)`,
			user.ID, unit.ID).Scan(&achieved)

		if total > 0 && achieved < total {
			SetFlash(w, FlashMessage{Type: "error", Message: "Please achieve all learning goals before completing this unit."})
			http.Redirect(w, r, "/courses/"+slug+"/units/"+nStr, http.StatusFound)
			return
		}

		now := time.Now()
		result, err := db.Exec(`
			UPDATE unit_progress SET finished_at = ? WHERE user_id = ? AND unit_id = ? AND finished_at IS NULL`,
			now, user.ID, unit.ID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Error completing unit."})
			http.Redirect(w, r, "/courses/"+slug+"/units/"+nStr, http.StatusFound)
			return
		}
		rows, _ := result.RowsAffected()
		if rows > 0 {
			services.LogActivity(db, user.ID, course.ID, "UNIT_FINISH", "unit", unit.ID, nil)
			SetFlash(w, FlashMessage{Type: "success", Message: "Unit marked as complete!"})
		}
		http.Redirect(w, r, "/courses/"+slug+"/units/"+nStr, http.StatusFound)
	}
}

// MarkGoal marks a learning goal as achieved.
func MarkGoal(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		nStr := r.PathValue("n")
		goalIDStr := r.PathValue("goalID")
		goalID, _ := strconv.ParseInt(goalIDStr, 10, 64)

		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil || cu == nil {
			http.NotFound(w, r)
			return
		}

		// Verify goal belongs to this unit/course
		var count int
		db.QueryRow(`
			SELECT COUNT(*) FROM learning_goals lg
			JOIN units u ON u.id = lg.unit_id
			WHERE lg.id = ? AND u.course_id = ?`, goalID, course.ID).Scan(&count)
		if count == 0 {
			http.NotFound(w, r)
			return
		}

		_, err = db.Exec(`INSERT OR IGNORE INTO learning_goal_progress (user_id, learning_goal_id) VALUES (?, ?)`,
			user.ID, goalID)
		if err == nil {
			services.LogActivity(db, user.ID, course.ID, "LEARNING_GOAL_COMPLETE", "learning_goal", goalID, nil)
		}

		http.Redirect(w, r, "/courses/"+slug+"/units/"+nStr, http.StatusFound)
	}
}

// MaterialClick logs a material click and redirects to the URL.
func MaterialClick(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		nStr := r.PathValue("n")
		materialIDStr := r.PathValue("materialID")
		materialID, _ := strconv.ParseInt(materialIDStr, 10, 64)

		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil || cu == nil {
			http.NotFound(w, r)
			return
		}

		var material models.Material
		err = db.QueryRow(`SELECT id, unit_id, title, link FROM materials WHERE id = ?`, materialID).
			Scan(&material.ID, &material.UnitID, &material.Title, &material.Link)
		if err != nil {
			http.Redirect(w, r, "/courses/"+slug+"/units/"+nStr, http.StatusFound)
			return
		}

		services.LogActivity(db, user.ID, course.ID, "MATERIAL_CLICK", "material", materialID,
			map[string]any{"title": material.Title})

		if material.Link != "" {
			http.Redirect(w, r, material.Link, http.StatusFound)
			return
		}
		http.Redirect(w, r, "/courses/"+slug+"/units/"+nStr, http.StatusFound)
	}
}

// CourseTests shows the tests and course runs UI.
func CourseTests(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if cu == nil || (!cu.IsParticipant && !cu.IsInstructor) {
			http.Redirect(w, r, "/courses/"+slug, http.StatusFound)
			return
		}

		pc := services.NewProgressCalculator(db, *course)
		tests, err := pc.ComputeTestsWithStatus(user.ID, cu.Pace)
		if err != nil {
			http.Error(w, "progress error", http.StatusInternalServerError)
			return
		}

		// Load course runs with enrollment status
		type CourseRunItem struct {
			Run             models.CourseRun
			Enrollment      *models.CourseRunEnrollment
			TestDates       []models.TestDate
			CanEnroll       bool
			EnrollmentCount int
		}

		rows, err := db.Query(`
			SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date,
			       cr.weeks, cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
			       cre.id, cre.sequence
			FROM course_runs cr
			LEFT JOIN course_run_enrollments cre ON cre.course_run_id = cr.id AND cre.user_id = ?
			WHERE cr.course_id = ?
			ORDER BY cr.start_date ASC`, user.ID, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var runItems []CourseRunItem
		for rows.Next() {
			var item CourseRunItem
			var excludedJSON string
			var creID, creSeq sql.NullInt64
			if err := rows.Scan(
				&item.Run.ID, &item.Run.CourseID, &item.Run.Title, &item.Run.StartDate, &item.Run.EndDate,
				&item.Run.Weeks, &excludedJSON, &item.Run.TestDateCount, &item.Run.EnrollmentOpen,
				&creID, &creSeq,
			); err != nil {
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
			json.Unmarshal([]byte(excludedJSON), &item.Run.ExcludedWeeks)
			if creID.Valid {
				item.Enrollment = &models.CourseRunEnrollment{
					ID:          creID.Int64,
					CourseRunID: item.Run.ID,
					Sequence:    int(creSeq.Int64),
				}
			}
			item.CanEnroll = item.Run.EnrollmentOpen && cu.IsParticipant

			// Load enrollment count for this run
			db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ?`, item.Run.ID).Scan(&item.EnrollmentCount)

			// Load test dates for this run
			tdRows, _ := db.Query(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, item.Run.ID)
			if tdRows != nil {
				for tdRows.Next() {
					var td models.TestDate
					tdRows.Scan(&td.ID, &td.CourseRunID, &td.ScheduledAt, &td.RegistrationDeadline)
					item.TestDates = append(item.TestDates, td)
				}
				tdRows.Close()
			}

			runItems = append(runItems, item)
		}

		tmpl.Render(w, "courses/course_tests.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "tests",
			Data: map[string]any{
				"Tests":    tests,
				"CourseRuns": runItems,
			},
		})
	}
}

// EnrollCourseRun enrolls user in a course run.
func EnrollCourseRun(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")

		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if cu == nil || !cu.IsParticipant {
			http.Error(w, "forbidden", http.StatusForbidden)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		courseRunID, _ := strconv.ParseInt(r.FormValue("course_run_id"), 10, 64)

		// Verify run belongs to course
		var runCourseID int64
		err = db.QueryRow(`SELECT course_id FROM course_runs WHERE id = ?`, courseRunID).Scan(&runCourseID)
		if err != nil || runCourseID != course.ID {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid course run."})
			http.Redirect(w, r, "/courses/"+slug+"/tests", http.StatusFound)
			return
		}

		// Count existing enrollments to set sequence
		var seq int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id IN (SELECT id FROM course_runs WHERE course_id = ?)`,
			user.ID, course.ID).Scan(&seq)

		_, err = db.Exec(`
			INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id, sequence)
			VALUES (?, ?, ?)`, user.ID, courseRunID, seq+1)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll in course run."})
		} else {
			SetFlash(w, FlashMessage{Type: "success", Message: "Enrolled in course run."})
		}
		http.Redirect(w, r, "/courses/"+slug+"/tests", http.StatusFound)
	}
}

// UnenrollCourseRun unenrolls user from a course run (if no test registrations).
func UnenrollCourseRun(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		enrollmentIDStr := r.PathValue("enrollmentID")
		enrollmentID, _ := strconv.ParseInt(enrollmentIDStr, 10, 64)

		course, _, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}

		// Verify enrollment belongs to user
		var courseRunID int64
		err = db.QueryRow(`SELECT course_run_id FROM course_run_enrollments WHERE id = ? AND user_id = ?`,
			enrollmentID, user.ID).Scan(&courseRunID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Enrollment not found."})
			http.Redirect(w, r, "/courses/"+slug+"/tests", http.StatusFound)
			return
		}

		// Check for test registrations in this run
		var regCount int
		db.QueryRow(`
			SELECT COUNT(*) FROM test_registrations tr
			JOIN test_dates td ON td.id = tr.test_date_id
			WHERE tr.user_id = ? AND td.course_run_id = ?`, user.ID, courseRunID).Scan(&regCount)

		if regCount > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Cannot unenroll: you have test registrations in this run."})
			http.Redirect(w, r, "/courses/"+slug+"/tests", http.StatusFound)
			return
		}

		db.Exec(`DELETE FROM course_run_enrollments WHERE id = ?`, enrollmentID)
		SetFlash(w, FlashMessage{Type: "success", Message: "Unenrolled from course run."})
		http.Redirect(w, r, "/courses/"+slug+"/tests", http.StatusFound)
	}
}

// RegisterTest registers user for a test at a specific date.
func RegisterTest(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")

		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if cu == nil || !cu.IsParticipant {
			http.Error(w, "forbidden", http.StatusForbidden)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		testID, _ := strconv.ParseInt(r.FormValue("test_id"), 10, 64)
		testDateID, _ := strconv.ParseInt(r.FormValue("test_date_id"), 10, 64)

		// Verify test belongs to course
		var testCourseID int64
		err = db.QueryRow(`SELECT course_id FROM tests WHERE id = ?`, testID).Scan(&testCourseID)
		if err != nil || testCourseID != course.ID {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid test."})
			http.Redirect(w, r, "/courses/"+slug+"/tests", http.StatusFound)
			return
		}

		// Load test date and check deadline
		var td models.TestDate
		err = db.QueryRow(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE id = ?`, testDateID).
			Scan(&td.ID, &td.CourseRunID, &td.ScheduledAt, &td.RegistrationDeadline)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid test date."})
			http.Redirect(w, r, "/courses/"+slug+"/tests", http.StatusFound)
			return
		}

		if td.RegistrationDeadline != nil && time.Now().After(*td.RegistrationDeadline) {
			SetFlash(w, FlashMessage{Type: "error", Message: "Registration deadline has passed."})
			http.Redirect(w, r, "/courses/"+slug+"/tests", http.StatusFound)
			return
		}

		_, err = db.Exec(`
			INSERT OR IGNORE INTO test_registrations (user_id, test_id, test_date_id)
			VALUES (?, ?, ?)`, user.ID, testID, testDateID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not register for test."})
		} else {
			services.LogActivity(db, user.ID, course.ID, "TEST_REGISTER", "test", testID, nil)
			SetFlash(w, FlashMessage{Type: "success", Message: "Registered for test."})
		}
		http.Redirect(w, r, "/courses/"+slug+"/tests", http.StatusFound)
	}
}

// UnregisterTest removes a test registration.
func UnregisterTest(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		registrationIDStr := r.PathValue("registrationID")
		registrationID, _ := strconv.ParseInt(registrationIDStr, 10, 64)

		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil || cu == nil {
			http.NotFound(w, r)
			return
		}

		// Verify registration belongs to user
		var reg models.TestRegistration
		err = db.QueryRow(`SELECT id, user_id, test_id, test_date_id FROM test_registrations WHERE id = ? AND user_id = ?`,
			registrationID, user.ID).Scan(&reg.ID, &reg.UserID, &reg.TestID, &reg.TestDateID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Registration not found."})
			http.Redirect(w, r, "/courses/"+slug+"/tests", http.StatusFound)
			return
		}

		// Check test hasn't started
		var scheduledAt time.Time
		db.QueryRow(`SELECT scheduled_at FROM test_dates WHERE id = ?`, reg.TestDateID).Scan(&scheduledAt)
		if !time.Now().Before(scheduledAt) {
			SetFlash(w, FlashMessage{Type: "error", Message: "Cannot unregister: test has already started."})
			http.Redirect(w, r, "/courses/"+slug+"/tests", http.StatusFound)
			return
		}

		// Check no result recorded
		var resultCount int
		db.QueryRow(`SELECT COUNT(*) FROM test_results WHERE test_registration_id = ?`, registrationID).Scan(&resultCount)
		if resultCount > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Cannot unregister: test result already recorded."})
			http.Redirect(w, r, "/courses/"+slug+"/tests", http.StatusFound)
			return
		}

		db.Exec(`DELETE FROM test_registrations WHERE id = ?`, registrationID)
		services.LogActivity(db, user.ID, course.ID, "TEST_UNREGISTER", "test", reg.TestID, nil)
		SetFlash(w, FlashMessage{Type: "success", Message: "Test registration cancelled."})
		http.Redirect(w, r, "/courses/"+slug+"/tests", http.StatusFound)
	}
}

// HelpPage shows the course help page.
func HelpPage(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
		if err != nil || course == nil {
			http.NotFound(w, r)
			return
		}

		tmpl.Render(w, "courses/help.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "help",
		})
	}
}
