import re

def replace_block(content, start_pattern, end_pattern, new_text):
    start_match = re.search(start_pattern, content)
    if not start_match:
        return content
    
    start_pos = start_match.start()
    brace_count = 0
    end_pos = -1
    for i in range(start_pos, len(content)):
        if content[i] == '{': brace_count += 1
        elif content[i] == '}':
            brace_count -= 1
            if brace_count == 0:
                end_pos = i + 1
                break
    
    if end_pos != -1:
        return content[:start_pos] + new_text + content[end_pos:]
    return content

# --- services/progress.go ---
with open('services/progress.go', 'r') as f:
    prog_content = f.read()

new_load_reg = """func (p *ProgressCalculator) loadTestRegistrationData(userID int64) (
	regMap map[int64]*models.TestRegistration,
	resultMap map[int64]*models.TestResult,
	testDateMap map[int64]*models.TestDate,
	err error,
) {
	regMap = make(map[int64]*models.TestRegistration)
	resultMap = make(map[int64]*models.TestResult)
	testDateMap = make(map[int64]*models.TestDate)

	resRows, err := p.db.Query(`
		SELECT tr.test_id, res.id, res.attended, res.percentage, res.passed, res.notes, res.recorded_at, res.recorded_by_id
		FROM test_results res
		JOIN test_registrations tr ON res.test_registration_id = tr.id
		JOIN tests t ON tr.test_id = t.id
		JOIN test_dates td ON tr.test_date_id = td.id
		JOIN course_runs cr ON td.course_run_id = cr.id
		WHERE tr.user_id = ? AND t.course_id = ? AND cr.status != 'demo'
		ORDER BY res.recorded_at DESC`, userID, p.course.ID)
	if err != nil {
		return nil, nil, nil, err
	}
	defer resRows.Close()

	testToResult := make(map[int64]*models.TestResult)
	for resRows.Next() {
		var tid int64
		var res models.TestResult
		if err := resRows.Scan(&tid, &res.ID, &res.Attended, &res.Percentage, &res.Passed, &res.Notes, &res.RecordedAt, &res.RecordedByID); err != nil {
			continue
		}
		if _, exists := testToResult[tid]; !exists {
			copy := res
			testToResult[tid] = &copy
		}
	}

	regRows, err := p.db.Query(`
		SELECT tr.id, tr.user_id, tr.test_id, tr.test_date_id, tr.registered_at
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		WHERE tr.user_id = ? AND t.course_id = ?
		ORDER BY tr.registered_at DESC`, userID, p.course.ID)
	if err != nil {
		return nil, nil, nil, err
	}
	defer regRows.Close()

	var activeRegIDs []int64
	for regRows.Next() {
		var r models.TestRegistration
		if err = regRows.Scan(&r.ID, &r.UserID, &r.TestID, &r.TestDateID, &r.RegisteredAt); err != nil {
			continue
		}
		if _, exists := regMap[r.TestID]; !exists {
			copy := r
			regMap[r.TestID] = &copy
			activeRegIDs = append(activeRegIDs, r.ID)

			if res, ok := testToResult[r.TestID]; ok {
				resultMap[r.ID] = res
			}
		}
	}

	for _, regID := range activeRegIDs {
		var td models.TestDate
		scanErr := p.db.QueryRow(`
			SELECT id, course_run_id, scheduled_at, registration_deadline
			FROM test_dates WHERE id = ?`, regID).Scan(
			&td.ID, &td.CourseRunID, &td.ScheduledAt, &td.RegistrationDeadline,
		)
		if scanErr == nil {
			copy := td
			testDateMap[regID] = &copy
		}
	}

	return regMap, resultMap, testDateMap, nil
}"""

prog_content = replace_block(prog_content, r"func \(p \*ProgressCalculator\) loadTestRegistrationData", "", new_load_reg)
with open('services/progress.go', 'w') as f:
    f.write(prog_content)

# --- handlers/instructor.go ---
with open('handlers/instructor.go', 'r') as f:
    inst_content = f.read()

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

new_enrollments = """func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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

		type enrolledRow struct {
			UserID     int64
			Username   string
			Email      string
			TargetRuns []models.CourseRun
		}
		var enrolled []enrolledRow
		eRows, err := db.Query(`
			SELECT u.id, u.username, u.email
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.course_run_id = ?
			ORDER BY u.username`, runID)
		if err == nil {
			for eRows.Next() {
				var row enrolledRow
				eRows.Scan(&row.UserID, &row.Username, &row.Email)

				var otherRuns []models.CourseRun
				orRows, err := db.Query(`
					SELECT cr.id, cr.title FROM course_runs cr
					WHERE cr.course_id = ? AND cr.id != ? 
					AND cr.id NOT IN (SELECT course_run_id FROM course_run_enrollments WHERE user_id = ?)
					ORDER BY cr.title`, course.ID, runID, row.UserID)
				if err == nil {
					for orRows.Next() {
						var cr models.CourseRun
						orRows.Scan(&cr.ID, &cr.Title)
						otherRuns = append(otherRuns, cr)
					}
					orRows.Close()
				}
				row.TargetRuns = otherRuns
				enrolled = append(enrolled, row)
			}
			eRows.Close()
		}

		type candidateRow struct {
			CourseUserID int64
			Username     string
			Email        string
		}
		var candidates []candidateRow
		cRows, err := db.Query(`
			SELECT cu2.id, u.username, u.email
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.course_id = ? AND cu2.is_participant = 1
			  AND u.id NOT IN (SELECT user_id FROM course_run_enrollments WHERE course_run_id = ?)
			ORDER BY u.username`, course.ID, runID)
		if err == nil {
			for cRows.Next() {
				var row candidateRow
				cRows.Scan(&row.CourseUserID, &row.Username, &row.Email)
				candidates = append(candidates, row)
			}
			cRows.Close()
		}

		tmpl.Render(w, "courses/course_run_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":        run,
				"Enrolled":   enrolled,
				"Candidates": candidates,
			},
		})
	}
}"""

inst_content = replace_block(inst_content, r"func CourseRunOverview", "", new_overview)
inst_content = replace_block(inst_content, r"func CourseRunEnrollments", "", new_enrollments)

# We also need to filter staff in the other two instructor overview functions.
# Let's do a simple string replacement for those.
inst_content = inst_content.replace("WHERE cu2.course_id = ? AND cu2.is_participant = 1", "WHERE cu2.course_id = ? AND cu2.is_participant = 1 AND u.is_staff = 0")

with open('handlers/instructor.go', 'w') as f:
    f.write(inst_content)
