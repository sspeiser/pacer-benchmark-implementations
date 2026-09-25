package handlers

import (
	"database/sql"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"net/http"
	"regexp"
	"strconv"
	"time"

	"pacer/models"
	"pacer/services"
)

// requireInstructor checks that the current user is an instructor for the course.
// Returns course and courseUser or writes error and returns nil, nil.
func requireInstructor(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil
	}
	if cu == nil || !cu.IsInstructor {
		http.Error(w, "forbidden", http.StatusForbidden)
		return nil, nil
	}
	return course, cu
}

// loadActiveInstructorRuns loads all active course runs where the given user is the assigned instructor.
func loadActiveInstructorRuns(db *sql.DB, userID int64, courseID int64) []models.CourseRun {
	rows, err := db.Query(`
		SELECT id, course_id, title, semester, study_program, course_level,
		       instructor_id, status, start_date, end_date, weeks, excluded_weeks,
		       test_date_count, enrollment_open
		FROM course_runs
		WHERE course_id = ? AND instructor_id = ? AND status = 'active'
		ORDER BY start_date ASC`, courseID, userID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var runs []models.CourseRun
	for rows.Next() {
		var run models.CourseRun
		var excludedJSON string
		if err := rows.Scan(
			&run.ID, &run.CourseID, &run.Title,
			&run.Semester, &run.StudyProgram, &run.CourseLevel,
			&run.InstructorID, &run.Status,
			&run.StartDate, &run.EndDate,
			&run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
		); err != nil {
			continue
		}
		json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
		runs = append(runs, run)
	}
	return runs
}

// CourseRunOverview shows the participant overview for a specific course run.
func CourseRunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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

		// Load the run
		var run models.CourseRun
		var excludedJSON string
		err := db.QueryRow(`
			SELECT id, course_id, title, semester, study_program, course_level, instructor_id, status,
			       start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open
			FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(
			&run.ID, &run.CourseID, &run.Title,
			&run.Semester, &run.StudyProgram, &run.CourseLevel,
			&run.InstructorID, &run.Status,
			&run.StartDate, &run.EndDate,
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

		// Load instructor name if set
		var instructor *models.User
		if run.InstructorID != nil {
			var inst models.User
			err := db.QueryRow(`SELECT id, email, username, '', first_name, last_name, is_staff, is_superuser, is_active, date_joined FROM users WHERE id = ?`,
				*run.InstructorID).Scan(&inst.ID, &inst.Email, &inst.Username, &inst.Password, &inst.FirstName, &inst.LastName, &inst.IsStaff, &inst.IsSuperuser, &inst.IsActive, &inst.DateJoined)
			if err == nil {
				instructor = &inst
			}
		}

		// Load enrolled participants
		rows, err := db.Query(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.course_run_id = ?
			ORDER BY u.username`, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type RunParticipantRow struct {
			User        models.User
			UnitsDone   int
			TotalUnits  int
			TestsDone   int
			TotalTests  int
			Failed      int
			NextUnit    int
			NextTest    int
			Status      string // "On track", "Behind", or "At risk"
			StatusClass string // CSS class
		}

		var totalUnits, totalTests int
		db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&totalUnits)
		db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id = ?`, course.ID).Scan(&totalTests)

		var participants []RunParticipantRow
		for rows.Next() {
			var p RunParticipantRow
			if err := rows.Scan(&p.User.ID, &p.User.Email, &p.User.Username, &p.User.FirstName, &p.User.LastName); err != nil {
				continue
			}
			p.TotalUnits = totalUnits
			p.TotalTests = totalTests

			// Count completed units
			db.QueryRow(`
				SELECT COUNT(*) FROM unit_progress up
				JOIN units u ON u.id = up.unit_id
				WHERE up.user_id = ? AND u.course_id = ? AND up.finished_at IS NOT NULL`,
				p.User.ID, course.ID).Scan(&p.UnitsDone)

			// Count passed tests
			db.QueryRow(`
				SELECT COUNT(*) FROM test_results tr
				JOIN test_registrations trg ON trg.id = tr.test_registration_id
				JOIN tests t ON t.id = trg.test_id
				WHERE trg.user_id = ? AND t.course_id = ? AND tr.passed = 1`,
				p.User.ID, course.ID).Scan(&p.TestsDone)

			// Count failed tests
			db.QueryRow(`
				SELECT COUNT(*) FROM test_results tr
				JOIN test_registrations trg ON trg.id = tr.test_registration_id
				JOIN tests t ON t.id = trg.test_id
				WHERE trg.user_id = ? AND t.course_id = ? AND tr.passed = 0`,
				p.User.ID, course.ID).Scan(&p.Failed)

			// Next unit (first incomplete unit by running_number)
			var nextUnitID sql.NullInt64
			db.QueryRow(`
				SELECT u.running_number FROM units u
				WHERE u.course_id = ?
				AND u.id NOT IN (SELECT up.unit_id FROM unit_progress up WHERE up.user_id = ? AND up.finished_at IS NOT NULL)
				ORDER BY u.running_number ASC LIMIT 1`,
				course.ID, p.User.ID).Scan(&nextUnitID)
			if nextUnitID.Valid {
				p.NextUnit = int(nextUnitID.Int64)
			}

			// Next test (first test without a passing result by running_number)
			var nextTestNum sql.NullInt64
			db.QueryRow(`
				SELECT t.running_number FROM tests t
				WHERE t.course_id = ?
				AND t.id NOT IN (
					SELECT trg2.test_id FROM test_results tr2
					JOIN test_registrations trg2 ON trg2.id = tr2.test_registration_id
					WHERE trg2.user_id = ? AND tr2.passed = 1
				)
				ORDER BY t.running_number ASC LIMIT 1`,
				course.ID, p.User.ID).Scan(&nextTestNum)
			if nextTestNum.Valid {
				p.NextTest = int(nextTestNum.Int64)
			}

			// Compute RAG status scoped to this run's schedule
			statusLevel := computeParticipantStatusForRun(db, *course, p.User.ID, run)
			switch statusLevel {
			case "RED":
				p.Status = "At risk"
				p.StatusClass = "status-red"
			case "YELLOW":
				p.Status = "Behind"
				p.StatusClass = "status-yellow"
			default:
				p.Status = "On track"
				p.StatusClass = "status-green"
			}

			participants = append(participants, p)
		}

		// CSV export
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="run_%d_participants.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Username", "Email", "Units Done", "Total Units", "Tests Passed", "Total Tests", "Failed", "Next Unit", "Next Test", "Status"})
			for _, p := range participants {
				cw.Write([]string{
					p.User.Username, p.User.Email,
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.TestsDone), strconv.Itoa(p.TotalTests),
					strconv.Itoa(p.Failed),
					strconv.Itoa(p.NextUnit), strconv.Itoa(p.NextTest),
					p.Status,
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
			ActiveRuns: loadActiveInstructorRuns(db, user.ID, course.ID),
			Data: map[string]any{
				"Run":          run,
				"Instructor":   instructor,
				"Participants": participants,
			},
		})
	}
}

// computeParticipantStatusForRun computes RAG status for a participant scoped to one course run's schedule.
// Returns "GREEN", "YELLOW", or "RED".
func computeParticipantStatusForRun(db *sql.DB, course models.Course, userID int64, run models.CourseRun) string {
	units := loadUnitsRaw(db, course.ID)
	if len(units) == 0 {
		return "GREEN"
	}

	tests := loadTestsRaw(db, course.ID)

	// Build due dates using this run's schedule (single run, pace=normal → 1 required run)
	dueDates := buildUnitDueDatesForRun(run, units)

	now := time.Now()
	overdueUnits := 0
	for _, unit := range units {
		due := dueDates[unit.ID]
		if due == nil || now.Before(*due) {
			continue // not yet due
		}
		var finishedAt sql.NullString
		db.QueryRow(`SELECT finished_at FROM unit_progress WHERE user_id = ? AND unit_id = ?`, userID, unit.ID).Scan(&finishedAt)
		if !finishedAt.Valid {
			overdueUnits++
		}
	}

	overdueTests := 0
	for _, test := range tests {
		due := dueDates[test.AfterUnitID]
		if due == nil || now.Before(*due) {
			continue
		}
		var passedCount int
		db.QueryRow(`
			SELECT COUNT(*) FROM test_results tr
			JOIN test_registrations trg ON trg.id = tr.test_registration_id
			WHERE trg.user_id = ? AND trg.test_id = ? AND tr.passed = 1`,
			userID, test.ID).Scan(&passedCount)
		if passedCount == 0 {
			overdueTests++
		}
	}

	if overdueUnits >= 4 || overdueTests >= 2 {
		return "RED"
	}
	if overdueUnits >= 2 || overdueTests >= 1 {
		return "YELLOW"
	}
	return "GREEN"
}

// buildUnitDueDatesForRun computes due dates for units based on a single run's schedule.
func buildUnitDueDatesForRun(run models.CourseRun, units []models.Unit) map[int64]*time.Time {
	berlin, _ := time.LoadLocation("Europe/Berlin")

	startDate, err := time.ParseInLocation("2006-01-02", run.StartDate, berlin)
	if err != nil {
		return nil
	}

	// Find first Sunday >= startDate
	weekday := int(startDate.Weekday())
	daysUntilSunday := (7 - weekday) % 7
	firstSunday := startDate.AddDate(0, 0, daysUntilSunday)

	// Build week numbers to dates, skipping excluded weeks
	effectiveWeeks := make(map[int]time.Time)
	overallWeek := 0
	for weekNum := 1; weekNum <= run.Weeks; weekNum++ {
		if run.ExcludedWeeks.Contains(weekNum) {
			continue
		}
		overallWeek++
		sunday := firstSunday.AddDate(0, 0, (weekNum-1)*7)
		due := time.Date(sunday.Year(), sunday.Month(), sunday.Day(), 23, 59, 59, 0, berlin)
		effectiveWeeks[overallWeek] = due
	}

	n := len(units)
	if n == 0 {
		return nil
	}

	dueDates := make(map[int64]*time.Time)
	for i, unit := range units {
		// sprint/normal pacing: floor(i * T / N) + 1
		dueWeek := (i * overallWeek) / n + 1
		if d, ok := effectiveWeeks[dueWeek]; ok {
			t := d
			dueDates[unit.ID] = &t
		} else {
			dueDates[unit.ID] = nil
		}
	}

	return dueDates
}

// loadUnitsRaw loads all units for a course ordered by running_number.
func loadUnitsRaw(db *sql.DB, courseID int64) []models.Unit {
	rows, err := db.Query(`
		SELECT id, course_id, running_number, title, created_at, updated_at
		FROM units WHERE course_id = ? ORDER BY running_number ASC`, courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var units []models.Unit
	for rows.Next() {
		var u models.Unit
		if err := rows.Scan(&u.ID, &u.CourseID, &u.RunningNumber, &u.Title, &u.CreatedAt, &u.UpdatedAt); err != nil {
			return nil
		}
		units = append(units, u)
	}
	return units
}

// loadTestsRaw loads all tests for a course ordered by running_number.
func loadTestsRaw(db *sql.DB, courseID int64) []models.Test {
	rows, err := db.Query(`
		SELECT id, course_id, running_number, title, description, after_unit_id
		FROM tests WHERE course_id = ? ORDER BY running_number ASC`, courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var tests []models.Test
	for rows.Next() {
		var t models.Test
		if err := rows.Scan(&t.ID, &t.CourseID, &t.RunningNumber, &t.Title, &t.Description, &t.AfterUnitID); err != nil {
			return nil
		}
		tests = append(tests, t)
	}
	return tests
}

// CourseRunEnrollments shows the enrollments page for a specific course run.
func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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

		// Load the run
		var run models.CourseRun
		err := db.QueryRow(`SELECT id, course_id, title FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(
			&run.ID, &run.CourseID, &run.Title)
		if err == sql.ErrNoRows {
			http.NotFound(w, r)
			return
		}
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		// Load enrolled participants for this run
		enrolledRows, err := db.Query(`
			SELECT u.id, u.email, u.username, cu2.id
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			JOIN course_users cu2 ON cu2.user_id = u.id AND cu2.course_id = ? AND cu2.is_participant = 1
			WHERE cre.course_run_id = ?
			ORDER BY u.username`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		type EnrolledParticipant struct {
			UserID     int64
			Email      string
			Username   string
			CourseUID  int64 // course_users.id for removal
		}
		var enrolled []EnrolledParticipant
		if enrolledRows != nil {
			for enrolledRows.Next() {
				var ep EnrolledParticipant
				enrolledRows.Scan(&ep.UserID, &ep.Email, &ep.Username, &ep.CourseUID)
				enrolled = append(enrolled, ep)
			}
			enrolledRows.Close()
		}

		// Load non-enrolled participants (course participants NOT enrolled in this run)
		notEnrolledRows, err := db.Query(`
			SELECT u.id, u.email, u.username, cu2.id
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.course_id = ? AND cu2.is_participant = 1
			AND u.id NOT IN (
				SELECT cre.user_id FROM course_run_enrollments cre WHERE cre.course_run_id = ?
			)
			ORDER BY u.username`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		type NotEnrolledParticipant struct {
			UserID    int64
			Email     string
			Username  string
			CourseUID int64
		}
		var notEnrolled []NotEnrolledParticipant
		if notEnrolledRows != nil {
			for notEnrolledRows.Next() {
				var p NotEnrolledParticipant
				notEnrolledRows.Scan(&p.UserID, &p.Email, &p.Username, &p.CourseUID)
				notEnrolled = append(notEnrolled, p)
			}
			notEnrolledRows.Close()
		}

		tmpl.Render(w, "courses/course_run_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			ActiveRuns: loadActiveInstructorRuns(db, user.ID, course.ID),
			Data: map[string]any{
				"Run":         run,
				"Enrolled":    enrolled,
				"NotEnrolled": notEnrolled,
			},
		})
	}
}

// EnrollInRun handles enrolling a participant in a specific course run.
// EnrollInRun dispatches POST on enrollments page: if course_user_id present → enroll;
// if user_id present → remove from run.
func EnrollInRun(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Verify run belongs to course and get title
		var runTitle string
		err := db.QueryRow(`SELECT title FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(&runTitle)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		redirectURL := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/enrollments"

		// Enroll action: form has course_user_id
		if courseUserIDStr := r.FormValue("course_user_id"); courseUserIDStr != "" {
			targetCourseUserID, _ := strconv.ParseInt(courseUserIDStr, 10, 64)

			// Look up the user from course_users
			var targetUserID int64
			err = db.QueryRow(`SELECT user_id FROM course_users WHERE id = ? AND course_id = ?`, targetCourseUserID, course.ID).Scan(&targetUserID)
			if err != nil {
				SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
				http.Redirect(w, r, redirectURL, http.StatusFound)
				return
			}

			var username string
			err = db.QueryRow(`SELECT username FROM users WHERE id = ?`, targetUserID).Scan(&username)
			if err != nil {
				username = strconv.FormatInt(targetUserID, 10)
			}

			// Check not already enrolled
			var existing int
			db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`, targetUserID, runID).Scan(&existing)
			if existing > 0 {
				SetFlash(w, FlashMessage{Type: "error", Message: "Participant already enrolled in this run."})
				http.Redirect(w, r, redirectURL, http.StatusFound)
				return
			}

			var seq int
			db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ?`, targetUserID).Scan(&seq)

			_, err = db.Exec(`INSERT INTO course_run_enrollments (user_id, course_run_id, sequence) VALUES (?, ?, ?)`,
				targetUserID, runID, seq+1)
			if err != nil {
				SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll participant."})
			} else {
				SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, runTitle)})
			}
			http.Redirect(w, r, redirectURL, http.StatusSeeOther)
			return
		}

		// Remove action: form has user_id
		if userIDStr := r.FormValue("user_id"); userIDStr != "" {
			targetUserID, _ := strconv.ParseInt(userIDStr, 10, 64)

			var username string
			err = db.QueryRow(`SELECT username FROM users WHERE id = ?`, targetUserID).Scan(&username)
			if err != nil {
				username = strconv.FormatInt(targetUserID, 10)
			}

			db.Exec(`DELETE FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`, targetUserID, runID)
			SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, runTitle)})
			http.Redirect(w, r, redirectURL, http.StatusSeeOther)
		}
	}
}

// InstructorDashboard shows the instructor dashboard.
func InstructorDashboard(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Stats
		var participantCount, requestCount, runCount int
		db.QueryRow(`SELECT COUNT(*) FROM course_users WHERE course_id = ? AND is_participant = 1`, course.ID).Scan(&participantCount)
		db.QueryRow(`SELECT COUNT(*) FROM course_access_requests WHERE course_id = ?`, course.ID).Scan(&requestCount)
		db.QueryRow(`SELECT COUNT(*) FROM course_runs WHERE course_id = ?`, course.ID).Scan(&runCount)

		tmpl.Render(w, "courses/instructor_dashboard.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			ActiveRuns: loadActiveInstructorRuns(db, user.ID, course.ID),
			Data: map[string]any{
				"ParticipantCount": participantCount,
				"RequestCount":     requestCount,
				"RunCount":         runCount,
			},
		})
	}
}

// InstructorOverview shows participant progress table.
func InstructorOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Load participants
		rows, err := db.Query(`
			SELECT u.id, u.email, u.first_name, u.last_name,
			       cu2.pace, cu2.granted_at
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.course_id = ? AND cu2.is_participant = 1
			ORDER BY u.last_name, u.first_name`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type ParticipantRow struct {
			User      models.User
			Pace      string
			GrantedAt time.Time
			Status    string
			UnitsDone int
			TotalUnits int
		}

		// Get total units count
		var totalUnits int
		db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&totalUnits)

		pc := services.NewProgressCalculator(db, *course)
		var participants []ParticipantRow
		for rows.Next() {
			var p ParticipantRow
			if err := rows.Scan(&p.User.ID, &p.User.Email, &p.User.FirstName, &p.User.LastName,
				&p.Pace, &p.GrantedAt); err != nil {
				continue
			}
			p.TotalUnits = totalUnits

			// Count completed units
			db.QueryRow(`
				SELECT COUNT(*) FROM unit_progress up
				JOIN units u ON u.id = up.unit_id
				WHERE up.user_id = ? AND u.course_id = ? AND up.finished_at IS NOT NULL`,
				p.User.ID, course.ID).Scan(&p.UnitsDone)

			// Compute RAG status
			status, _ := pc.ParticipantStatus(p.User.ID, p.Pace)
			p.Status = status

			participants = append(participants, p)
		}

		// CSV export
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="participants_%s.csv"`, slug))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Email", "First Name", "Last Name", "Pace", "Units Done", "Total Units", "Status"})
			for _, p := range participants {
				cw.Write([]string{
					p.User.Email, p.User.FirstName, p.User.LastName,
					p.Pace,
					strconv.Itoa(p.UnitsDone),
					strconv.Itoa(p.TotalUnits),
					p.Status,
				})
			}
			cw.Flush()
			return
		}

		tmpl.Render(w, "courses/participant_overview.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			ActiveRuns: loadActiveInstructorRuns(db, user.ID, course.ID),
			Data: map[string]any{
				"Participants": participants,
			},
		})
	}
}

// ManageAccessRequests shows pending access requests.
func ManageAccessRequests(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		rows, err := db.Query(`
			SELECT car.id, car.user_id, car.requested_at,
			       u.email, u.first_name, u.last_name
			FROM course_access_requests car
			JOIN users u ON u.id = car.user_id
			WHERE car.course_id = ?
			ORDER BY car.requested_at ASC`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type RequestRow struct {
			ID          int64
			User        models.User
			RequestedAt time.Time
		}
		var requests []RequestRow
		for rows.Next() {
			var req RequestRow
			rows.Scan(&req.ID, &req.User.ID, &req.RequestedAt,
				&req.User.Email, &req.User.FirstName, &req.User.LastName)
			requests = append(requests, req)
		}

		tmpl.Render(w, "courses/manage_access_requests.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			ActiveRuns: loadActiveInstructorRuns(db, user.ID, course.ID),
			Data: map[string]any{
				"Requests": requests,
			},
		})
	}
}

// ApproveAccessRequest approves a pending access request with pace.
func ApproveAccessRequest(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		reqIDStr := r.PathValue("id")
		reqID, _ := strconv.ParseInt(reqIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		pace := r.FormValue("pace")
		if pace == "" {
			pace = "normal"
		}

		// Get the request
		var userID int64
		err := db.QueryRow(`SELECT user_id FROM course_access_requests WHERE id = ? AND course_id = ?`,
			reqID, course.ID).Scan(&userID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Request not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/requests", http.StatusFound)
			return
		}

		// Create or update course_users
		_, err = db.Exec(`
			INSERT INTO course_users (user_id, course_id, is_participant, pace)
			VALUES (?, ?, 1, ?)
			ON CONFLICT(user_id, course_id) DO UPDATE SET
				is_participant = 1,
				pace = excluded.pace,
				updated_at = CURRENT_TIMESTAMP`,
			userID, course.ID, pace)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Error granting access."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/requests", http.StatusFound)
			return
		}

		// Delete the request
		db.Exec(`DELETE FROM course_access_requests WHERE id = ?`, reqID)

		SetFlash(w, FlashMessage{Type: "success", Message: "Access request approved."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/requests", http.StatusFound)
	}
}

// RejectAccessRequest deletes a pending access request.
func RejectAccessRequest(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		reqIDStr := r.PathValue("id")
		reqID, _ := strconv.ParseInt(reqIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		db.Exec(`DELETE FROM course_access_requests WHERE id = ? AND course_id = ?`, reqID, course.ID)
		SetFlash(w, FlashMessage{Type: "success", Message: "Access request rejected."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/requests", http.StatusFound)
	}
}

// ManageParticipants shows all course participants.
func ManageParticipants(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		rows, err := db.Query(`
			SELECT u.id, u.email, u.first_name, u.last_name,
			       cu2.id, cu2.is_participant, cu2.is_instructor, cu2.pace, cu2.granted_at
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.course_id = ? AND cu2.is_participant = 1
			ORDER BY u.last_name, u.first_name`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type ParticipantItem struct {
			User       models.User
			CourseUser models.CourseUser
		}
		var participants []ParticipantItem
		for rows.Next() {
			var item ParticipantItem
			rows.Scan(
				&item.User.ID, &item.User.Email, &item.User.FirstName, &item.User.LastName,
				&item.CourseUser.ID, &item.CourseUser.IsParticipant, &item.CourseUser.IsInstructor,
				&item.CourseUser.Pace, &item.CourseUser.GrantedAt,
			)
			participants = append(participants, item)
		}

		tmpl.Render(w, "courses/manage_participants.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			ActiveRuns: loadActiveInstructorRuns(db, user.ID, course.ID),
			Data: map[string]any{
				"Participants": participants,
			},
		})
	}
}

// RemoveParticipant removes the participant role from a user.
func RemoveParticipant(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		userIDStr := r.PathValue("id")
		targetUserID, _ := strconv.ParseInt(userIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Check if user is also instructor
		var cu models.CourseUser
		err := db.QueryRow(`SELECT id, is_instructor FROM course_users WHERE user_id = ? AND course_id = ?`,
			targetUserID, course.ID).Scan(&cu.ID, &cu.IsInstructor)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/participants", http.StatusFound)
			return
		}

		if cu.IsInstructor {
			// Only remove participant flag
			db.Exec(`UPDATE course_users SET is_participant = 0, updated_at = CURRENT_TIMESTAMP WHERE id = ?`, cu.ID)
		} else {
			// Delete entirely
			db.Exec(`DELETE FROM course_users WHERE id = ?`, cu.ID)
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Participant removed."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/participants", http.StatusFound)
	}
}

// ChangeParticipantPace changes the pace for a participant.
func ChangeParticipantPace(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		userIDStr := r.PathValue("id")
		targetUserID, _ := strconv.ParseInt(userIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		pace := r.FormValue("pace")

		db.Exec(`UPDATE course_users SET pace = ?, updated_at = CURRENT_TIMESTAMP WHERE user_id = ? AND course_id = ?`,
			pace, targetUserID, course.ID)

		SetFlash(w, FlashMessage{Type: "success", Message: "Pace updated."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/participants", http.StatusFound)
	}
}

// ManageCourseRuns shows the course runs list as a sortable/filterable table.
func ManageCourseRuns(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Read filter params (GET)
		statusFilter := r.URL.Query().Get("status")
		scope := r.URL.Query().Get("scope")

		var runs []models.CourseRunWithInstructor

		// Build query: join course_runs with users for instructor
		query := `SELECT cr.id, cr.course_id, cr.title, cr.semester, cr.study_program,
		               cr.course_level, cr.instructor_id, cr.status,
		               cr.start_date, cr.end_date, cr.weeks, cr.excluded_weeks,
		               cr.test_date_count, cr.enrollment_open
		        FROM course_runs cr WHERE cr.course_id = ?`

		args := []interface{}{course.ID}

		// Scope filter: "my" shows only runs assigned to current user
		if scope == "my" {
			query += ` AND cr.instructor_id = ?`
			args = append(args, user.ID)
		}

		// Status filter
		if statusFilter != "" && statusFilter != "all" {
			query += ` AND cr.status = ?`
			args = append(args, statusFilter)
		}

		// Sort: semester DESC (NULLs last), study_program ASC, course_level ASC
		query += ` ORDER BY CASE WHEN cr.semester IS NULL THEN 1 ELSE 0 END,
		            cr.semester DESC, cr.study_program ASC, cr.course_level ASC`

		rows, err := db.Query(query, args...)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		for rows.Next() {
			var run models.CourseRunWithInstructor
			var excludedJSON string
			if err := rows.Scan(
				&run.Run.ID, &run.Run.CourseID, &run.Run.Title,
				&run.Run.Semester, &run.Run.StudyProgram, &run.Run.CourseLevel,
				&run.Run.InstructorID, &run.Run.Status,
				&run.Run.StartDate, &run.Run.EndDate,
				&run.Run.Weeks, &excludedJSON, &run.Run.TestDateCount, &run.Run.EnrollmentOpen,
			); err != nil {
				continue
			}

			// Load instructor name if set
			if run.Run.InstructorID != nil {
				var inst models.User
				err := db.QueryRow(`SELECT id, email, username, '', first_name, last_name, is_staff, is_superuser, is_active, date_joined FROM users WHERE id = ?`, *run.Run.InstructorID).Scan(
					&inst.ID, &inst.Email, &inst.Username, &inst.Password, &inst.FirstName, &inst.LastName, &inst.IsStaff, &inst.IsSuperuser, &inst.IsActive, &inst.DateJoined,
				)
				if err == nil {
					run.Instructor = &inst
				}
			}

			// Count test dates
			db.QueryRow(`SELECT COUNT(*) FROM test_dates WHERE course_run_id = ?`, run.Run.ID).Scan(&run.TestDates)

			// Count enrollments
			db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ?`, run.Run.ID).Scan(&run.Enrollments)

			runs = append(runs, run)
		}

		tmpl.Render(w, "courses/manage_course_runs.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			ActiveRuns: loadActiveInstructorRuns(db, user.ID, course.ID),
			Data: map[string]any{
				"CourseRuns":    runs,
				"StatusFilter":  statusFilter,
				"Scope":         scope,
				"CurrentUserID": user.ID,
			},
		})
	}
}

// CreateCourseRun shows the course run creation form.
func CreateCourseRun(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		instructors := loadInstructorCandidates(db, course.ID)

		tmpl.Render(w, "courses/courserun_create.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			ActiveRuns: loadActiveInstructorRuns(db, user.ID, course.ID),
			Data: map[string]any{
				"Instructors": instructors,
			},
		})
	}
}

// CreateCourseRunPost handles the course run creation form submission.
func CreateCourseRunPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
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
		excludedWeeksStr := r.FormValue("excluded_weeks")
		testDateCountStr := r.FormValue("test_date_count")

		if title == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "Title is required."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new", http.StatusFound)
			return
		}

		if startDate == "" || endDate == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "Start and end dates are required."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new", http.StatusFound)
			return
		}

		if status != "demo" {
			re := regexp.MustCompile(`^\d{4}-(SS|WS)$`)
			if semester != "" && !re.MatchString(semester) {
				SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new", http.StatusFound)
				return
			}
		}

		if status == "" {
			status = "active"
		}

		weeks := 12
		if weeksStr != "" {
			w, _ := strconv.Atoi(weeksStr)
			if w > 0 {
				weeks = w
			}
		}

		testDateCount := 6
		if testDateCountStr != "" {
			t, _ := strconv.Atoi(testDateCountStr)
			if t > 0 {
				testDateCount = t
			}
		}

		excludedWeeksJSON := "[]"
		if excludedWeeksStr != "" {
			var ew []int
			for _, part := range splitComma(excludedWeeksStr) {
				if w, err := strconv.Atoi(part); err == nil {
					ew = append(ew, w)
				}
			}
			data, _ := json.Marshal(ew)
			excludedWeeksJSON = string(data)
		}

		var instructorID *int64
		if instructorIDStr != "" {
			id, err := strconv.ParseInt(instructorIDStr, 10, 64)
			if err == nil && id > 0 {
				instructorID = &id
			}
		}

		var semesterPtr *string
		if semester != "" {
			semesterPtr = &semester
		}
		var studyProgramPtr *string
		if studyProgram != "" {
			studyProgramPtr = &studyProgram
		}
		var courseLevelPtr *string
		if courseLevel != "" {
			courseLevelPtr = &courseLevel
		}

		_, err := db.Exec(`INSERT INTO course_runs (course_id, title, semester, study_program, course_level, instructor_id, status, start_date, end_date, weeks, excluded_weeks, test_date_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
			course.ID, title, semesterPtr, studyProgramPtr, courseLevelPtr, instructorID, status, startDate, endDate, weeks, excludedWeeksJSON, testDateCount)

		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not create course run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusSeeOther)
	}
}

// EditCourseRun shows the course run edit form.
func EditCourseRun(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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
		err := db.QueryRow(`SELECT id, course_id, title, semester, study_program, course_level, instructor_id, status, start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(
			&run.ID, &run.CourseID, &run.Title, &run.Semester, &run.StudyProgram, &run.CourseLevel, &run.InstructorID, &run.Status, &run.StartDate, &run.EndDate, &run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
		)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		instructors := loadInstructorCandidates(db, course.ID)

		tmpl.Render(w, "courses/courserun_edit.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			ActiveRuns: loadActiveInstructorRuns(db, user.ID, course.ID),
			Data: map[string]any{
				"Run":         run,
				"Instructors": instructors,
			},
		})
	}
}

// EditCourseRunPost handles the course run edit form submission.
func EditCourseRunPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Verify run exists and belongs to course
		var existingStatus string
		err := db.QueryRow(`SELECT status FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(&existingStatus)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		_ = existingStatus // used for validation context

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
		excludedWeeksStr := r.FormValue("excluded_weeks")
		testDateCountStr := r.FormValue("test_date_count")

		if title == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "Title is required."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit/", http.StatusFound)
			return
		}

		if startDate == "" || endDate == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "Start and end dates are required."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit/", http.StatusFound)
			return
		}

		if status != "demo" {
			re := regexp.MustCompile(`^\d{4}-(SS|WS)$`)
			if semester != "" && !re.MatchString(semester) {
				SetFlash(w, FlashMessage{Type: "error", Message: "Semester must look like 2026-WS or 2026-SS."})
				http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit/", http.StatusFound)
				return
			}
		}

		if status == "" {
			status = "active"
		}

		weeks := 12
		if weeksStr != "" {
			w, _ := strconv.Atoi(weeksStr)
			if w > 0 {
				weeks = w
			}
		}

		testDateCount := 6
		if testDateCountStr != "" {
			t, _ := strconv.Atoi(testDateCountStr)
			if t > 0 {
				testDateCount = t
			}
		}

		excludedWeeksJSON := "[]"
		if excludedWeeksStr != "" {
			var ew []int
			for _, part := range splitComma(excludedWeeksStr) {
				if w, err := strconv.Atoi(part); err == nil {
					ew = append(ew, w)
				}
			}
			data, _ := json.Marshal(ew)
			excludedWeeksJSON = string(data)
		}

		var instructorID *int64
		if instructorIDStr != "" {
			id, err := strconv.ParseInt(instructorIDStr, 10, 64)
			if err == nil && id > 0 {
				instructorID = &id
			}
		}

		var semesterPtr *string
		if semester != "" {
			semesterPtr = &semester
		}
		var studyProgramPtr *string
		if studyProgram != "" {
			studyProgramPtr = &studyProgram
		}
		var courseLevelPtr *string
		if courseLevel != "" {
			courseLevelPtr = &courseLevel
		}

		_, err = db.Exec(`UPDATE course_runs SET title = ?, semester = ?, study_program = ?, course_level = ?, instructor_id = ?, status = ?, start_date = ?, end_date = ?, weeks = ?, excluded_weeks = ?, test_date_count = ? WHERE id = ?`,
			title, semesterPtr, studyProgramPtr, courseLevelPtr, instructorID, status, startDate, endDate, weeks, excludedWeeksJSON, testDateCount, runID)

		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not update course run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit/", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusSeeOther)
	}
}

// CourseRunTestDates shows test dates for a course run with record results / export / generate actions.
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

		var run models.CourseRun
		err := db.QueryRow(`SELECT id, course_id, title FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(&run.ID, &run.CourseID, &run.Title)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		tdRows, err := db.Query(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		type TestDateItem struct {
			TestDate          models.TestDate
			RegistrationCount int
		}
		var testDates []TestDateItem
		if tdRows != nil {
			for tdRows.Next() {
				var td TestDateItem
				tdRows.Scan(&td.TestDate.ID, &td.TestDate.CourseRunID, &td.TestDate.ScheduledAt, &td.TestDate.RegistrationDeadline)
				db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ?`, td.TestDate.ID).Scan(&td.RegistrationCount)
				testDates = append(testDates, td)
			}
			tdRows.Close()
		}

		tmpl.Render(w, "courses/courserun_test_dates.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			ActiveRuns: loadActiveInstructorRuns(db, user.ID, course.ID),
			Data: map[string]any{
				"Run":         run,
				"TestDates":   testDates,
			},
		})
	}
}

// loadInstructorCandidates returns every staff user and every course instructor.
func loadInstructorCandidates(db *sql.DB, courseID int64) []models.User {
	rows, err := db.Query(`
		SELECT DISTINCT u.id, u.email, u.username, '', u.first_name, u.last_name, u.is_staff, u.is_superuser, u.is_active, u.date_joined
		FROM users u
		WHERE u.is_staff = 1 OR u.id IN (SELECT user_id FROM course_users WHERE course_id = ? AND is_instructor = 1)
		ORDER BY u.username`, courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var users []models.User
	for rows.Next() {
		var u models.User
		rows.Scan(&u.ID, &u.Email, &u.Username, &u.Password, &u.FirstName, &u.LastName, &u.IsStaff, &u.IsSuperuser, &u.IsActive, &u.DateJoined)
		users = append(users, u)
	}
	return users
}

// CourseRunSchedule shows the week grid for a course run.
func CourseRunSchedule(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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
			SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open
			FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(
			&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.EndDate,
			&run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
		)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)

		// Load test dates
		tdRows, _ := db.Query(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, runID)
		var testDates []models.TestDate
		if tdRows != nil {
			for tdRows.Next() {
				var td models.TestDate
				tdRows.Scan(&td.ID, &td.CourseRunID, &td.ScheduledAt, &td.RegistrationDeadline)
				testDates = append(testDates, td)
			}
			tdRows.Close()
		}

		weeks, err := services.BuildCourseRunSchedule(run, testDates)
		if err != nil {
			http.Error(w, "schedule error", http.StatusInternalServerError)
			return
		}

		tmpl.Render(w, "courses/course_run_schedule.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			ActiveRuns: loadActiveInstructorRuns(db, user.ID, course.ID),
			Data: map[string]any{
				"Run":   run,
				"Weeks": weeks,
			},
		})
	}
}

// CreateTestDatesForm shows the test date creation form.
func CreateTestDatesForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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
		err := db.QueryRow(`SELECT id, course_id, title, start_date, test_date_count FROM course_runs WHERE id = ? AND course_id = ?`,
			runID, course.ID).Scan(&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.TestDateCount)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Existing test dates
		tdRows, _ := db.Query(`SELECT id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at`, runID)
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
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			ActiveRuns: loadActiveInstructorRuns(db, user.ID, course.ID),
			Data: map[string]any{
				"Run":           run,
				"ExistingDates": existing,
			},
		})
	}
}

// CreateTestDatesPost saves new test dates.
func CreateTestDatesPost(db *sql.DB) http.HandlerFunc {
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

		var run models.CourseRun
		err := db.QueryRow(`SELECT id, course_id, test_date_count FROM course_runs WHERE id = ? AND course_id = ?`,
			runID, course.ID).Scan(&run.ID, &run.CourseID, &run.TestDateCount)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		firstDateStr := r.FormValue("first_date")
		firstTimeStr := r.FormValue("first_time")
		intervalWeeksStr := r.FormValue("interval")
		numberOfTestsStr := r.FormValue("number_of_tests")
		skipDatesStr := r.FormValue("skip_dates") // comma-separated dates
		removeExisting := r.FormValue("remove_existing") == "1"

		if firstDateStr == "" || firstTimeStr == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "First date and time are required."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/create-test-dates/", http.StatusFound)
			return
		}

		intervalWeeks, _ := strconv.Atoi(intervalWeeksStr)
		if intervalWeeks < 1 {
			intervalWeeks = 1
		}

		if numberOfTests, err := strconv.Atoi(numberOfTestsStr); err == nil && numberOfTests > 0 {
			run.TestDateCount = numberOfTests
		}

		berlin, _ := time.LoadLocation("Europe/Berlin")
		firstDateTime, err := time.ParseInLocation("2006-01-02 15:04", firstDateStr+" "+firstTimeStr, berlin)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid date/time format."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/create-test-dates/", http.StatusFound)
			return
		}

		// Parse skip dates
		skipSet := make(map[string]bool)
		if skipDatesStr != "" {
			for _, d := range splitComma(skipDatesStr) {
				skipSet[d] = true
			}
		}

		if removeExisting {
			// Delete test dates with no registrations
			db.Exec(`
				DELETE FROM test_dates WHERE course_run_id = ? AND id NOT IN (
					SELECT test_date_id FROM test_registrations
				)`, runID)
		}

		// Generate dates
		count := run.TestDateCount
		generated := 0
		current := firstDateTime
		for generated < count {
			dateKey := current.Format("2006-01-02")
			if !skipSet[dateKey] {
				// registration_deadline = midnight (00:00) the day before in Berlin
				deadline := time.Date(current.Year(), current.Month(), current.Day(), 0, 0, 0, 0, berlin)
				deadline = deadline.AddDate(0, 0, -1)

				db.Exec(`INSERT INTO test_dates (course_run_id, scheduled_at, registration_deadline) VALUES (?, ?, ?)`,
					runID, current, deadline)
				generated++
			}
			current = current.AddDate(0, 0, intervalWeeks*7)
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Created %d test dates.", generated)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
	}
}

func splitComma(s string) []string {
	var result []string
	for _, part := range splitBy(s, ',') {
		if trimmed := trimSpace(part); trimmed != "" {
			result = append(result, trimmed)
		}
	}
	return result
}

func splitBy(s string, sep rune) []string {
	var parts []string
	start := 0
	for i, c := range s {
		if c == sep {
			parts = append(parts, s[start:i])
			start = i + 1
		}
	}
	parts = append(parts, s[start:])
	return parts
}

func trimSpace(s string) string {
	start, end := 0, len(s)
	for start < end && (s[start] == ' ' || s[start] == '\t' || s[start] == '\n' || s[start] == '\r') {
		start++
	}
	for end > start && (s[end-1] == ' ' || s[end-1] == '\t' || s[end-1] == '\n' || s[end-1] == '\r') {
		end--
	}
	return s[start:end]
}

// ExportTestDateCSV exports test registrations for a test date as CSV.
func ExportTestDateCSV(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		testDateIDStr := r.PathValue("id")
		testDateID, _ := strconv.ParseInt(testDateIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Verify test date belongs to this course
		var runCourseID int64
		err := db.QueryRow(`
			SELECT cr.course_id FROM test_dates td
			JOIN course_runs cr ON cr.id = td.course_run_id
			WHERE td.id = ?`, testDateID).Scan(&runCourseID)
		if err != nil || runCourseID != course.ID {
			http.NotFound(w, r)
			return
		}

		rows, err := db.Query(`
			SELECT u.email, u.first_name, u.last_name, t.title, t.running_number,
			       tr.registered_at,
			       res.attended, res.score, res.passed, res.notes
			FROM test_registrations tr
			JOIN users u ON u.id = tr.user_id
			JOIN tests t ON t.id = tr.test_id
			LEFT JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.test_date_id = ?
			ORDER BY u.last_name, u.first_name`, testDateID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		w.Header().Set("Content-Type", "text/csv")
		w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="test_date_%d.csv"`, testDateID))
		cw := csv.NewWriter(w)
		cw.Write([]string{"Email", "First Name", "Last Name", "Test", "Test #", "Registered At", "Attended", "Score (%)", "Passed", "Notes"})

		for rows.Next() {
			var email, firstName, lastName, testTitle string
			var testNum int
			var registeredAt time.Time
			var attended sql.NullInt64
			var score sql.NullFloat64
			var passed sql.NullInt64
			var notes sql.NullString
			rows.Scan(&email, &firstName, &lastName, &testTitle, &testNum,
				&registeredAt, &attended, &score, &passed, &notes)

			scoreStr := ""
			if score.Valid {
				scoreStr = fmt.Sprintf("%.2f", score.Float64)
			}

			cw.Write([]string{
				email, firstName, lastName, testTitle, strconv.Itoa(testNum),
				registeredAt.Format("2006-01-02 15:04"),
				nullIntToStr(attended), scoreStr,
				nullIntToBool(passed), notes.String,
			})
		}
		cw.Flush()
	}
}

// RecordTestResultsForm shows the results recording form.
func RecordTestResultsForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		testDateIDStr := r.PathValue("id")
		testDateID, _ := strconv.ParseInt(testDateIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		var td models.TestDate
		err := db.QueryRow(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE id = ?`, testDateID).
			Scan(&td.ID, &td.CourseRunID, &td.ScheduledAt, &td.RegistrationDeadline)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Verify belongs to course
		var runCourseID int64
		db.QueryRow(`SELECT course_id FROM course_runs WHERE id = ?`, td.CourseRunID).Scan(&runCourseID)
		if runCourseID != course.ID {
			http.NotFound(w, r)
			return
		}

		type RegistrationRow struct {
			Reg    models.TestRegistration
			User   models.User
			Test   models.Test
			Result *models.TestResult
		}

		rows, err := db.Query(`
			SELECT tr.id, tr.user_id, tr.test_id, tr.test_date_id,
			       u.email, u.first_name, u.last_name,
			       t.id, t.running_number, t.title,
			       res.id, res.attended, res.score, res.passed, res.notes
			FROM test_registrations tr
			JOIN users u ON u.id = tr.user_id
			JOIN tests t ON t.id = tr.test_id
			LEFT JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.test_date_id = ?
			ORDER BY t.running_number, u.last_name, u.first_name`, testDateID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var registrations []RegistrationRow
		for rows.Next() {
			var row RegistrationRow
			var resID, resAttended, resPassed sql.NullInt64
			var resScore sql.NullFloat64
			var resNotes sql.NullString
			rows.Scan(
				&row.Reg.ID, &row.Reg.UserID, &row.Reg.TestID, &row.Reg.TestDateID,
				&row.User.Email, &row.User.FirstName, &row.User.LastName,
				&row.Test.ID, &row.Test.RunningNumber, &row.Test.Title,
				&resID, &resAttended, &resScore, &resPassed, &resNotes,
			)
			if resID.Valid {
				res := &models.TestResult{
					ID:                 resID.Int64,
					TestRegistrationID: row.Reg.ID,
					Attended:           resAttended.Int64 == 1,
					Notes:              resNotes.String,
				}
				if resScore.Valid {
					s := resScore.Float64
					res.Score = &s
				}
				if resPassed.Valid {
					passed := resPassed.Int64 == 1
					res.Passed = &passed
				}
				row.Result = res
			}
			registrations = append(registrations, row)
		}

		tmpl.Render(w, "courses/record_test_results.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			ActiveRuns: loadActiveInstructorRuns(db, user.ID, course.ID),
			Data: map[string]any{
				"TestDate":      td,
				"Registrations": registrations,
			},
		})
	}
}

// RecordTestResultsPost saves test results.
func RecordTestResultsPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		testDateIDStr := r.PathValue("id")
		testDateID, _ := strconv.ParseInt(testDateIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		// Verify test date belongs to course
		var runCourseID int64
		err := db.QueryRow(`SELECT cr.course_id FROM test_dates td JOIN course_runs cr ON cr.id = td.course_run_id WHERE td.id = ?`, testDateID).Scan(&runCourseID)
		if err != nil || runCourseID != course.ID {
			http.NotFound(w, r)
			return
		}

		// Parse form: reg_ID_attended, reg_ID_points, reg_ID_passed, reg_ID_notes
		// Get all registration IDs for this test date
		rows, err := db.Query(`SELECT id FROM test_registrations WHERE test_date_id = ?`, testDateID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		var regIDs []int64
		for rows.Next() {
			var id int64
			rows.Scan(&id)
			regIDs = append(regIDs, id)
		}
		rows.Close()

		// Validate all scores first — reject if any are out of 0-100 range
		type parsedRow struct {
			regID    int64
			attended bool
			score    *float64
			passed   *bool
			notes    string
		}

		var parsedRows []parsedRow
		for _, regID := range regIDs {
			key := strconv.FormatInt(regID, 10)
			attended := r.FormValue("attended_"+key) == "1"
			scoreStr := r.FormValue("points_"+key)
			passedStr := r.FormValue("passed_"+key)
			notes := r.FormValue("notes_"+key)

			var score *float64
			if scoreStr != "" {
				s, err := strconv.ParseFloat(scoreStr, 64)
				if err == nil {
					// Validate range: must be between 0 and 100 inclusive
					if s < 0 || s > 100 {
						SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("Score %.2f is outside the valid range (0–100). Enter a percentage between 0 and 100.", s)})
						http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
						return
					}
					score = &s
				}
			}
			var passed *bool
			if passedStr == "1" {
				t := true
				passed = &t
			} else if passedStr == "0" {
				f := false
				passed = &f
			}

			parsedRows = append(parsedRows, parsedRow{
				regID:    regID,
				attended: attended,
				score:    score,
				passed:   passed,
				notes:    notes,
			})
		}

		// Save all rows
		for _, pr := range parsedRows {
			_, err = db.Exec(`
				INSERT INTO test_results (test_registration_id, attended, score, passed, notes, recorded_by_id)
				VALUES (?, ?, ?, ?, ?, ?)
				ON CONFLICT(test_registration_id) DO UPDATE SET
					attended = excluded.attended,
					score = excluded.score,
					passed = excluded.passed,
					notes = excluded.notes,
					recorded_at = CURRENT_TIMESTAMP,
					recorded_by_id = excluded.recorded_by_id`,
				pr.regID, boolToInt(pr.attended), pr.score, pr.passed, pr.notes, user.ID)
			if err != nil {
				// Log but continue
				_ = err
			}
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Results saved."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
	}
}

func nullIntToStr(n sql.NullInt64) string {
	if !n.Valid {
		return ""
	}
	return strconv.FormatInt(n.Int64, 10)
}

func nullIntToBool(n sql.NullInt64) string {
	if !n.Valid {
		return ""
	}
	if n.Int64 == 1 {
		return "Yes"
	}
	return "No"
}

func boolToInt(b bool) int {
	if b {
		return 1
	}
	return 0
}
