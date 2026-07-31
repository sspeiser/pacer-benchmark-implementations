import sys

with open('handlers/instructor.go', 'r') as f:
    content = f.read()

# CourseRunOverview
old_overview = """func CourseRunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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

		rows, err := db.Query(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name,
			       COALESCE(cu2.pace, 'normal')
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			LEFT JOIN course_users cu2 ON cu2.user_id = u.id AND cu2.course_id = ?
			WHERE cre.course_run_id = ?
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

			units, _ := pc.ComputeUnitsWithStatus(p.User.ID, pace)
			p.TotalUnits = len(units)
			for _, u := range units {
				if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
					p.UnitsDone++
				} else if p.NextUnit == "" {
					p.NextUnit = u.Unit.Title
				}
			}

			tests, _ := pc.ComputeTestsWithStatus(p.User.ID, pace)
			p.TotalTests = len(tests)
			for _, t := range tests {
				passed := t.Status == services.StatusPassedOnTime || t.Status == services.StatusPassedLate
				if passed {
					p.TestsDone++
				} else if p.NextTest == "" {
					p.NextTest = t.Test.Title
				}
				if t.Status == services.StatusFailed {
					p.Failed++
				}
			}

			status, _ := pc.ParticipantStatus(p.User.ID, pace)
			p.StatusLabel, p.StatusClass = participantStatusBadge(status)

			participants = append(participants, p)
		}

		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="run_%d_participants.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Username", "Email", "Units Done", "Total Units", "Tests Done", "Total Tests", "Failed", "Next Unit", "Next Test", "Status"})
			for _, p := range participants {
				cw.Write([]string{
					p.User.Username, p.User.Email,
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.TestsDone), strconv.Itoa(p.TotalTests),
					strconv.Itoa(p.Failed), p.NextUnit, p.NextTest, p.StatusLabel,
				})
			}
			cw.Flush()
			return
		}

		statusLabel := run.StatusLabel()
		tmpl.Render(w, "courses/course_run_overview.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":            run,
				"InstructorName": runInstructorName(db, run),
				"StatusLabel":    statusLabel,
				"StatusClass":    "status-" + run.Status,
				"Participants":   participants,
			},
		})
	}
}"""

new_overview = """func CourseRunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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

		rows, err := db.Query(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name,
			       COALESCE(cu2.pace, 'normal'),
			       (SELECT COUNT(*) FROM course_run_enrollments cre2 WHERE cre2.user_id = u.id) as run_count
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
			var runCount int
			if err := rows.Scan(&p.User.ID, &p.User.Email, &p.User.Username,
				&p.User.FirstName, &p.User.LastName, &pace, &runCount); err != nil {
				continue
			}
			p.RunCount = runCount

			units, _ := pc.ComputeUnitsWithStatus(p.User.ID, pace)
			p.TotalUnits = len(units)
			for _, u := range units {
				if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
					p.UnitsDone++
				} else if p.NextUnit == "" {
					p.NextUnit = u.Unit.Title
				}
			}

			tests, _ := pc.ComputeTestsWithStatus(p.User.ID, pace)
			p.TotalTests = len(tests)
			for _, t := range tests {
				passed := t.Status == services.StatusPassedOnTime || t.Status == services.StatusPassedLate
				if passed {
					p.TestsDone++
				} else if p.NextTest == "" {
					p.NextTest = t.Test.Title
				}
				if t.Status == services.StatusFailed {
					p.Failed++
				}
			}

			status, _ := pc.ParticipantStatus(p.User.ID, pace)
			p.StatusLabel, p.StatusClass = participantStatusBadge(status)

			participants = append(participants, p)
		}

		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="run_%d_participants.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Username", "Email", "Course Runs", "Units Done", "Total Units", "Tests Done", "Total Tests", "Failed", "Next Unit", "Next Test", "Status"})
			for _, p := range participants {
				cw.Write([]string{
					p.User.Username, p.User.Email,
					strconv.Itoa(p.RunCount), strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.TestsDone), strconv.Itoa(p.TotalTests),
					strconv.Itoa(p.Failed), p.NextUnit, p.NextTest, p.StatusLabel,
				})
			}
			cw.Flush()
			return
		}

		statusLabel := run.StatusLabel()
		tmpl.Render(w, "courses/course_run_overview.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":            run,
				"InstructorName": runInstructorName(db, run),
				"StatusLabel":    statusLabel,
				"StatusClass":    "status-" + run.Status,
				"Participants":   participants,
			},
		})
	}
}"""

content = content.replace(old_overview, new_overview)

with open('handlers/instructor.go', 'w') as f:
    f.write(content)
