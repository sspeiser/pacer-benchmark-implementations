import sys

with open('services/progress.go', 'r') as f:
    content = f.read()

old_text = """	// loadTestRegistrationData loads the most recent registration per test, plus results and test dates.
	func (p *ProgressCalculator) loadTestRegistrationData(userID int64) (
		regMap map[int64]*models.TestRegistration,
		resultMap map[int64]*models.TestResult,
		testDateMap map[int64]*models.TestDate,
		err error,
	) {
		regMap = make(map[int64]*models.TestRegistration)
		resultMap = make(map[int64]*models.TestResult)
		testDateMap = make(map[int64]*models.TestDate)

		// Load registrations (most recent per test)
		rows, err := p.db.Query(`
			SELECT tr.id, tr.user_id, tr.test_id, tr.test_date_id, tr.registered_at
			FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			WHERE tr.user_id = ? AND t.course_id = ?
			ORDER BY tr.registered_at DESC`, userID, p.course.ID)
		if err != nil {
			return
		}
		defer rows.Close()

		var regIDs []int64
		var testDateIDs []int64
		for rows.Next() {
			var r models.TestRegistration
			if err = rows.Scan(&r.ID, &r.UserID, &r.TestID, &r.TestDateID, &r.RegisteredAt); err != nil {
				return
			}
			// Only keep most recent per test
			if _, exists := regMap[r.TestID]; !exists {
				copy := r
				regMap[r.TestID] = &copy
				regIDs = append(regIDs, r.ID)
				testDateIDs = append(testDateIDs, r.TestDateID)
			}
		}
		if err = rows.Err(); err != nil {
			return
		}

		// Load results for those registrations
		for _, regID := range regIDs {
			var res models.TestResult
			scanErr := p.db.QueryRow(`
				SELECT id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id
				FROM test_results WHERE test_registration_id = ?`, regID).Scan(
				&res.ID, &res.TestRegistrationID, &res.Attended, &res.Percentage, &res.Passed,
				&res.Notes, &res.RecordedAt, &res.RecordedByID,
			)
			if scanErr == nil {
				copy := res
				resultMap[regID] = &copy
			}
		}

		// Load test dates
		for _, tdID := range testDateIDs {
			var td models.TestDate
			scanErr := p.db.QueryRow(`
				SELECT id, course_run_id, scheduled_at, registration_deadline
				FROM test_dates WHERE id = ?`, tdID).Scan(
				&td.ID, &td.CourseRunID, &td.ScheduledAt, &td.RegistrationDeadline,
			)
			if scanErr == nil {
				copy := td
				testDateMap[tdID] = &copy
			}
		}

		return
	}"""

new_text = """	// loadTestRegistrationData loads test results and registrations across all runs for a user.
	func (p *ProgressCalculator) loadTestRegistrationData(userID int64) (
		regMap map[int64]*models.TestRegistration,
		resultMap map[int64]*models.TestResult,
		testDateMap map[int64]*models.TestDate,
		err error,
	) {
		regMap = make(map[int64]*models.TestRegistration)
		resultMap = make(map[int64]*models.TestResult)
		testDateMap = make(map[int64]*models.TestDate)

		// 1. Find the most recent non-demo result for each test in the course.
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

		// 2. Load current registrations (most recent per test).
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

				// 3. Link the aggregated result to this current registration for UI/status.
				if res, ok := testToResult[r.TestID]; ok {
					resultMap[r.ID] = res
				}
			}
		}

		// 4. Load test dates for these registrations.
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

updated_content = content.replace(old_text, new_text)
with open('services/progress.go', 'w') as f:
    f.write(updated_content)
