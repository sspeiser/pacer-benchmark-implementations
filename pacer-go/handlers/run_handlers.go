package handlers

import (
	"database/sql"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"net/http"
	"strconv"
	"strings"
	"time"

	"pacer/models"
)

// activeRunsForUser returns Active course runs where the given user is the assigned instructor (via cr.instructor_id).
func activeRunsForUser(db *sql.DB, slug string, userID int64) ([]*models.CourseRun, error) {
	var courseID int64
	if err := db.QueryRow(`SELECT id FROM courses WHERE slug = ?`, slug).Scan(&courseID); err != nil {
		return nil, err
	}

	rows, err := db.Query(`
		SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks,
		       test_date_count, enrollment_open, semester, study_program,
		       course_level, instructor_id, status
		FROM course_runs WHERE course_id = ? AND status = 'active'`, courseID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var runs []*models.CourseRun
	for rows.Next() {
		var cr models.CourseRun
		var excludedJSON string
		var instructorID sql.NullInt64
		if err := rows.Scan(&cr.ID, &cr.CourseID, &cr.Title, &cr.StartDate, &cr.EndDate,
			&cr.Weeks, &excludedJSON, &cr.TestDateCount, &cr.EnrollmentOpen,
			&cr.Semester, &cr.StudyProgram, &cr.CourseLevel, &instructorID, &cr.Status); err != nil {
			continue
		}
		json.Unmarshal([]byte(excludedJSON), &cr.ExcludedWeeks)
		if instructorID.Valid {
			cr.InstructorID = &instructorID.Int64
		}
		runs = append(runs, &cr)
	}

	var result []*models.CourseRun
	for _, cr := range runs {
		if cr.InstructorID != nil && *cr.InstructorID == userID {
			result = append(result, cr)
		}
	}
	return result, nil
}

// ParticipantRow displays one row in a course-run overview table.
type ParticipantRow struct {
	Name        string
	Email       string
	UnitsDone   int
	TestsDone   int
	Failed      int
	NextUnit    string // unit title or "—"
	NextTest    string // test title or "—"
	Status      string // GREEN / YELLOW / RED
	StatusLabel string
}

// computeEffectiveWeek counts how many non-excluded weeks there are up to and including weekNum.
func computeEffectiveWeek(weeks, excludedWeeks int) (effectiveWeek int, totalEffective int) {
	for w := 1; w <= weeks && w <= effectiveWeek+999; w++ {
		if totalEffective == 0 && effectiveWeek == 0 {
			totalEffective = w // placeholder
		}
	}
	return effectiveWeek, totalEffective
}

// loadRunParticipantStats computes per-participant progress scoped to a single run.
func loadRunParticipantStats(db *sql.DB, userID, courseID, runID int64) (ParticipantRow, error) {
	var stats ParticipantRow

	// Get participant name and email
	var firstName, lastName string
	err := db.QueryRow(`
		SELECT u.first_name, u.last_name, u.email
		FROM users u
		JOIN course_users cu ON cu.user_id = u.id
		WHERE cu.user_id = ? AND cu.course_id = ? AND cu.is_participant = 1`, userID, courseID).Scan(
		&firstName, &lastName, &stats.Email)
	if err != nil {
		return stats, err
	}
	name := firstName + " " + lastName
	if strings.TrimSpace(name) == " " || strings.TrimSpace(name) == "" {
		name = ""
	}
	stats.Name = name

	// Total units for this course
	var totalUnits int
	db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, courseID).Scan(&totalUnits)

	// Count completed units for this user across the course's units
	if totalUnits == 0 {
		return stats, nil
	}

	// Get actual unit IDs for the course
	unitRows, _ := db.Query(`SELECT id FROM units WHERE course_id = ?`, courseID)
	var unitIDs []int64
	for unitRows.Next() {
		var id int64
		unitRows.Scan(&id)
		unitIDs = append(unitIDs, id)
	}
	unitRows.Close()

	queryPlaceholders := make([]string, len(unitIDs))
	args := make([]interface{}, 1+len(unitIDs))
	args[0] = userID
	for i, id := range unitIDs {
		queryPlaceholders[i] = "?"
		args[i+1] = id
	}
	completedQuery := fmt.Sprintf("SELECT COUNT(*) FROM unit_progress WHERE user_id = ? AND unit_id IN (%s)", strings.Join(queryPlaceholders, ","))
	db.QueryRow(completedQuery, args...).Scan(&stats.UnitsDone)

	// Build due dates for this single run's schedule
	run, err := loadCourseRun(db, runID, courseID)
	if err != nil {
		return stats, nil
	}

	startDateStr := run.StartDate
	berlin, _ := time.LoadLocation("Europe/Berlin")
	var startDate time.Time
	if startDateStr != "" {
		startDate, _ = time.ParseInLocation("2006-01-02", startDateStr, berlin)
	}
	if startDate.IsZero() {
		startDate = time.Now().Truncate(24 * time.Hour)
	}

	weekday := int(startDate.Weekday())
	daysUntilSunday := (7 - weekday) % 7
	firstSunday := startDate.AddDate(0, 0, daysUntilSunday)

	// Collect all course units with titles
	unitRows2, _ := db.Query(`SELECT id, running_number, title FROM units WHERE course_id = ? ORDER BY running_number ASC`, courseID)
	type unitInfo struct {
		ID    int64
		Title string
	}
	var units []unitInfo
	for unitRows2.Next() {
		var u unitInfo
		unitRows2.Scan(&u.ID, &u.Title, &u.Title)
		units = append(units, u)
	}
	unitRows2.Close()

	n := len(units)
	if n == 0 {
		return stats, nil
	}

	// Count total effective weeks (non-excluded) for this run
	totalEffectiveWeeks := 0
	for w := 1; w <= run.Weeks; w++ {
		if !run.ExcludedWeeks.Contains(w) {
			totalEffectiveWeeks++
		}
	}

	// Build due dates using the sprint/normal formula: floor(i * T / N) + 1
	weekToDate := make(map[int]time.Time)
	for weekNum := 1; weekNum <= run.Weeks; weekNum++ {
		if run.ExcludedWeeks.Contains(weekNum) {
			continue
		}
		effectiveWeek := totalEffectiveWeeks // will be corrected below
		effW := 0
		for w := 1; w <= weekNum; w++ {
			if !run.ExcludedWeeks.Contains(w) {
				effW++
			}
		}
		effectiveWeek = effW
		sunday := firstSunday.AddDate(0, 0, (weekNum-1)*7)
		due := time.Date(sunday.Year(), sunday.Month(), sunday.Day(), 23, 59, 59, 0, berlin)
		weekToDate[effectiveWeek] = due
	}

	projectedTotalWeeks := totalEffectiveWeeks

	dueDateByID := make(map[int64]*time.Time)
	for i, u := range units {
		var dueWeek int
		if n > 0 {
			dueWeek = int(float64(i)*float64(projectedTotalWeeks)/float64(n)) + 1
		} else {
			dueWeek = 1
		}
		if dueWeek > projectedTotalWeeks {
			dueWeek = projectedTotalWeeks
		}
		if d, ok := weekToDate[dueWeek]; ok {
			dueDateByID[u.ID] = &d
		}
	}

	now := time.Now()

	// Load tests for this course
	testRows, _ := db.Query(`SELECT id, after_unit_id, title FROM tests WHERE course_id = ? ORDER BY running_number ASC`, courseID)
	type testInfo struct {
		ID          int64
		AfterUnitID int64
		Title       string
	}
	var tests []testInfo
	for testRows.Next() {
		var t testInfo
		testRows.Scan(&t.ID, &t.AfterUnitID, &t.Title)
		tests = append(tests, t)
	}
	testRows.Close()

	// Count tests done (passed results in this run) and failed
	for _, t := range tests {
		var passed sql.NullInt64
		db.QueryRow(`
			SELECT r.passed FROM test_results r
			JOIN test_registrations tr ON tr.id = r.test_registration_id
			JOIN test_dates td ON td.id = tr.test_date_id
			WHERE tr.user_id = ? AND tr.test_id = ? AND td.course_run_id = ?`,
			userID, t.ID, runID).Scan(&passed)
		if passed.Valid {
			if passed.Int64 == 1 {
				stats.TestsDone++
			} else {
				stats.Failed++
			}
		}
	}

	// Find next unit (first not-completed with earliest due date)
	nextUnitTitle := "—"
	nextDue := now.Add(time.Hour * 24 * 365) // far future default
	for _, u := range units {
		var finishedAt sql.NullTime
		db.QueryRow(`SELECT finished_at FROM unit_progress WHERE user_id = ? AND unit_id = ?`, userID, u.ID).Scan(&finishedAt)
		if finishedAt.Valid {
			continue
		}
		dd, ok := dueDateByID[u.ID]
		if !ok || dd == nil {
			continue
		}
		if nextDue.After(*dd) {
			nextDue = *dd
			nextUnitTitle = u.Title
		}
	}
	if nextUnitTitle == "—" {
		// Everything completed or no due dates; check earliest overdue (past due, not finished)
		for _, u := range units {
			var finishedAt sql.NullTime
			db.QueryRow(`SELECT finished_at FROM unit_progress WHERE user_id = ? AND unit_id = ?`, userID, u.ID).Scan(&finishedAt)
			if finishedAt.Valid {
				continue
			}
			dd := dueDateByID[u.ID]
			if dd == nil || now.Before(*dd) {
				continue
			}
			nextUnitTitle = u.Title
			break
		}
	}
	stats.NextUnit = nextUnitTitle

	// Find next test (earliest overdue test without a passing result in this run)
	nextTestTitle := "—"
	for _, t := range tests {
		dd, ok := dueDateByID[t.AfterUnitID]
		if !ok || dd == nil || now.Before(*dd) {
			continue // not yet due
		}
		var passed sql.NullInt64
		db.QueryRow(`
			SELECT r.passed FROM test_results r
			JOIN test_registrations tr ON tr.id = r.test_registration_id
			JOIN test_dates td ON td.id = tr.test_date_id
			WHERE tr.user_id = ? AND tr.test_id = ? AND td.course_run_id = ?`,
			userID, t.ID, runID).Scan(&passed)
		if !passed.Valid || passed.Int64 == 0 {
			nextTestTitle = t.Title
			break
		}
	}
	stats.NextTest = nextTestTitle

	// Compute overall status
	overdueUnits := 0
	for _, u := range units {
		var finishedAt sql.NullTime
		db.QueryRow(`SELECT finished_at FROM unit_progress WHERE user_id = ? AND unit_id = ?`, userID, u.ID).Scan(&finishedAt)
		if finishedAt.Valid {
			continue
		}
		dd := dueDateByID[u.ID]
		if dd != nil && now.After(*dd) {
			overdueUnits++
		}
	}

	overdueTests := 0
	for _, t := range tests {
		dd := dueDateByID[t.AfterUnitID]
		if dd == nil || now.Before(*dd) {
			continue
		}
		var regCount int
		db.QueryRow(`
			SELECT COUNT(*) FROM test_registrations tr
			JOIN test_dates td ON td.id = tr.test_date_id
			WHERE tr.user_id = ? AND tr.test_id = ? AND td.course_run_id = ?`,
			userID, t.ID, runID).Scan(&regCount)
		if regCount == 0 {
			overdueTests++
			continue
		}
		var passed sql.NullInt64
		db.QueryRow(`
			SELECT r.passed FROM test_results r
			JOIN test_registrations tr ON tr.id = r.test_registration_id
			JOIN test_dates td ON td.id = tr.test_date_id
			WHERE tr.user_id = ? AND tr.test_id = ? AND td.course_run_id = ?`,
			userID, t.ID, runID).Scan(&passed)
		if !passed.Valid || passed.Int64 == 0 {
			overdueTests++
		}
	}

	if overdueUnits >= 4 || overdueTests >= 2 {
		stats.Status = "RED"
		stats.StatusLabel = "At risk"
	} else if overdueUnits >= 2 || overdueTests >= 1 {
		stats.Status = "YELLOW"
		stats.StatusLabel = "Behind"
	} else {
		stats.Status = "GREEN"
		stats.StatusLabel = "On track"
	}

	return stats, nil
}

// CourseRunOverview shows a single run's overview with its participants.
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

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Load instructor display name
		var instructorName string
		var instructorSet bool
		if run.InstructorID != nil && *run.InstructorID > 0 {
			err = db.QueryRow(`SELECT username FROM users WHERE id = ?`, *run.InstructorID).Scan(&instructorName)
			instructorSet = err == nil
		}

		// Load participant IDs enrolled in this run
		enrolledRows, err := db.Query(`
			SELECT cre.user_id FROM course_run_enrollments cre
			WHERE cre.course_run_id = ?`, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var enrolledIDs []int64
		for enrolledRows.Next() {
			var uid int64
			enrolledRows.Scan(&uid)
			enrolledIDs = append(enrolledIDs, uid)
		}
		enrolledRows.Close()

		var participants []ParticipantRow
		if len(enrolledIDs) > 0 {
			// Build IN clause for user IDs
			placeholders := make([]string, len(enrolledIDs))
			args := make([]interface{}, len(enrolledIDs)+1)
			for i, uid := range enrolledIDs {
				placeholders[i] = "?"
				args[i] = uid
			}
			args[len(enrolledIDs)] = course.ID

			rowQuery := fmt.Sprintf(
				"SELECT cu.user_id, u.first_name, u.last_name, u.email "+
					"FROM course_users cu JOIN users u ON u.id = cu.user_id "+
					"WHERE cu.course_id = ? AND cu.user_id IN (%s) ORDER BY u.last_name, u.first_name",
				strings.Join(placeholders, ","),
			)
			partRows, _ := db.Query(rowQuery, args...)
			if partRows != nil {
				defer partRows.Close()
				for partRows.Next() {
					var uid int64
					var firstName, lastName, email string
					partRows.Scan(&uid, &firstName, &lastName, &email)

					pstats, err := loadRunParticipantStats(db, uid, course.ID, runID)
					if err != nil {
						continue
					}
					nameFromDB := firstName + " " + lastName
					if strings.TrimSpace(nameFromDB) == " " || strings.TrimSpace(nameFromDB) == "" {
						pstats.Name = ""
					} else {
						pstats.Name = nameFromDB
					}
					pstats.Email = email
					participants = append(participants, pstats)
				}
			}
		}

		// CSV export
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="run_%d_participants.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Name", "Email", "Units Done", "Tests Done", "Failed", "Next Unit", "Next Test", "Status"})
			for _, p := range participants {
				name := p.Name
				if name == "" {
					name = p.Email // fallback — should always have an email
				}
				cw.Write([]string{
					name,
					p.Email,
					strconv.Itoa(p.UnitsDone),
					strconv.Itoa(p.TestsDone),
					strconv.Itoa(p.Failed),
					p.NextUnit,
					p.NextTest,
					p.StatusLabel,
				})
			}
			cw.Flush()
			return
		}

		// Determine status badge for the run itself
		runStatusLabel := run.StatusLabel()
		var runStatusClass string
		switch run.Status {
		case "completed":
			runStatusClass = "status-green"
		case "demo":
			runStatusClass = "status-registered"
		default:
			runStatusClass = "status-green"
		}

		activeRuns, _ := activeRunsForUser(db, slug, user.ID)
		if activeRuns == nil {
			activeRuns = []*models.CourseRun{}
		}

		tmpl.Render(w, "courses/run_overview.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			ActiveRuns: activeRuns,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":             run,
				"InstructorName": func() string { if instructorSet && instructorName != "" { return instructorName } else { return "Needs review" } },
				"RunStatusLabel": runStatusLabel,
				"RunStatusClass": runStatusClass,
				"Participants":   participants,
			},
		})
	}
}

// CourseRunEnrollments shows the enroll/remove page for a single run.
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

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Currently enrolled users (id + email)
		enrolledRows, _ := db.Query(`
			SELECT cre.user_id, u.email FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.course_run_id = ?`, runID)
		type EnrolledUser struct {
			UserID int64
			Email  string
		}
		var enrolled []EnrolledUser
		if enrolledRows != nil {
			defer enrolledRows.Close()
			for enrolledRows.Next() {
				var eu EnrolledUser
				enrolledRows.Scan(&eu.UserID, &eu.Email)
				enrolled = append(enrolled, eu)
			}
		}

		// Available users (have access to the course but not enrolled in this run)
		availRows, _ := db.Query(`
			SELECT cu.id AS course_user_id, u.username, u.email FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.is_participant = 1
			AND cu.user_id NOT IN (SELECT user_id FROM course_run_enrollments WHERE course_run_id = ?)`,
			course.ID, runID)
		type AvailableUser struct {
			CourseUserID int64
			Name   string // username
			Email  string
		}
		var available []AvailableUser
		if availRows != nil {
			defer availRows.Close()
			for availRows.Next() {
				var au AvailableUser
				availRows.Scan(&au.CourseUserID, &au.Name, &au.Email)
				available = append(available, au)
			}
		}

		activeRuns, _ := activeRunsForUser(db, slug, user.ID)
		if activeRuns == nil {
			activeRuns = []*models.CourseRun{}
		}

		tmpl.Render(w, "courses/run_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			ActiveRuns: activeRuns,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":       run,
				"Enrolled":  enrolled,
				"Available": available,
			},
		})
	}
}

// EnrollInCourseRun handles enrollment POST for a course run.
func EnrollInCourseRun(db *sql.DB) http.HandlerFunc {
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

		// Load the run for flash message title
		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid course run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusSeeOther)
			return
		}

		courseUserID, _ := strconv.ParseInt(r.FormValue("course_user_id"), 10, 64)

		// Verify run belongs to this course
		var runCourseID int64
		err = db.QueryRow(`SELECT course_id FROM course_runs WHERE id = ?`, runID).Scan(&runCourseID)
		if err != nil || runCourseID != course.ID {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid course run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusSeeOther)
			return
		}

		// Check if already enrolled
		var existing int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`, runID, courseUserID).Scan(&existing)
		if existing > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "User is already enrolled in this run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusSeeOther)
			return
		}

		// Get the participant's username for the flash message
		var username string
		db.QueryRow(`SELECT username FROM users WHERE id = ?`, courseUserID).Scan(&username)

		_, err = db.Exec(`INSERT INTO course_run_enrollments (user_id, course_run_id) VALUES (?, ?)`, courseUserID, runID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("Could not enroll %s.", username)})
		} else {
			SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in '%s'.", username, run.Title)})
		}
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusSeeOther)
	}
}

// RemoveFromCourseRun handles removal POST for a course run.
func RemoveFromCourseRun(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		targetUserID, _ := strconv.ParseInt(r.FormValue("user_id"), 10, 64)

		// Load the run for flash message title
		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid course run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusSeeOther)
			return
		}

		// Get the participant's username for the flash message
		var username string
		db.QueryRow(`SELECT username FROM users WHERE id = ?`, targetUserID).Scan(&username)

		db.Exec(`DELETE FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`, runID, targetUserID)
		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from '%s'.", username, run.Title)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments", http.StatusSeeOther)
	}
}
