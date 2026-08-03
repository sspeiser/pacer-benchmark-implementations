// runOverviewParticipant is one row of a run's overview participant table.
type runOverviewParticipant struct {
	User                  models.User
	RunCount              int
	UnitsDone             int
	TotalUnits            int
	TestsDone             int
	TotalTests            int
	TestFailures          int       // Total failed sittings across all tests and runs (replaces Failed column)
	OpenFailures          string    // Number of open failures on next test, or non-numeric placeholder if no next test
	DaysSinceLastAttended string    // Whole days since last attended test, or non-numeric placeholder if never attended.
	RegisteredAhead       bool      // Has a registration scheduled for future date?
	StatusLabel           string
	StatusClass           string
}

// CourseRunOverview shows the participants enrolled in one run with their per-participant progress figures, scoped to that run's roster.
func CourseRunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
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

		// Staff-role users never contribute to progression figures.
		rows, err := db.Query(`
				SELECT u.id, u.email, u.username, u.first_name, u.last_name,
				       COALESCE(cu2.pace, 'normal')
				FROM course_run_enrollments cre
				JOIN users u ON u.id = cre.user_id
				LEFT JOIN course_users cu2 ON cu2.user_id = u.id AND cu2.course_id = ?
				WHERE cre.course_run_id = ? AND u.is_staff = 0
				ORDER BY u.last_name, u.first_name, u.username`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		pc := services.NewProgressCalculator(db, *course)
		var participants []runOverviewParticipant
		for rows.Next() {
			var p runOverviewParticipant
			var pace string
			if err := rows.Scan(&p.User.ID, &p.User.Email, &p.User.Username,
				&p.User.FirstName, &p.User.LastName, &pace); err != nil {
				continue
			}

			db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments cre JOIN course_runs cr ON cr.id = cre.course_run_id WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'demo'`, p.User.ID, course.ID).Scan(&p.RunCount)

			units := pc.ComputeUnitsWithStatus(p.User.ID, pace)[0:]
			p.TotalUnits = len(units)
			for _, u := range units {
				if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
					p.UnitsDone++
				} else if p.NextUnit == "" {
					p.NextUnit = u.Unit.Title // Keep for backward compat but we remove column later
				}
			}

			tests := pc.ComputeTestsWithStatus(p.User.ID, pace)[0:]
			p.TotalTests = len(tests)
			for _, t := range tests {
				passed := t.Status == services.StatusPassedOnTime || t.Status == services.StatusPassedLate
				if passed {
					p.TestsDone++
				} else if p.NextTest == "" && t.TestID != 0 /* Need next test ID */{
					var nt int64 = -1; // placeholder for actual computation needed
				}
				if t.Status == services.StatusFailed {
					p.Failed++ // Keep but we will replace TestFailures with total failed sittings instead
				}
