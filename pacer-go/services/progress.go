package services

import (
	"database/sql"
	"encoding/json"
	"math"
	"time"

	"pacer/models"
)

// Status constants for units and tests.
const (
	// Unit statuses
	StatusCompleted      = "COMPLETED"
	StatusCompletedLate  = "COMPLETED_LATE"
	StatusInProgress     = "IN_PROGRESS"
	StatusBehind         = "BEHIND"
	StatusNotYetDue      = "NOT_YET_DUE"
	StatusNotStarted     = "NOT_STARTED"

	// Test statuses
	StatusPassedOnTime         = "PASSED_ON_TIME"
	StatusPassedLate           = "PASSED_LATE"
	StatusFailed               = "FAILED"
	StatusRegisteredNotGraded  = "REGISTERED_NOT_GRADED"
	StatusOverdue              = "OVERDUE"

	// Participant statuses
	ParticipantGreen  = "GREEN"
	ParticipantYellow = "YELLOW"
	ParticipantRed    = "RED"
)

// UnitWithStatus bundles a unit with computed schedule info.
type UnitWithStatus struct {
	Unit      models.Unit
	DueDate   *time.Time
	Progress  *models.UnitProgress
	Status    string
	LearningGoals  []LearningGoalWithStatus
	Materials      []models.Material
	// For the units list page
	AllGoalsAchieved bool
}

// LearningGoalWithStatus bundles a goal with achieved status.
type LearningGoalWithStatus struct {
	Goal     models.LearningGoal
	Achieved bool
}

// TestWithStatus bundles a test with computed schedule info.
type TestWithStatus struct {
	Test         models.Test
	DueDate      *time.Time
	Registration *models.TestRegistration
	Result       *models.TestResult
	TestDate     *models.TestDate
	Status       string
}

// ProgressCalculator computes progress and schedules for a participant.
type ProgressCalculator struct {
	db     *sql.DB
	course models.Course
}

// NewProgressCalculator creates a ProgressCalculator.
func NewProgressCalculator(db *sql.DB, course models.Course) *ProgressCalculator {
	return &ProgressCalculator{db: db, course: course}
}

// loadEnrolledRuns returns enrolled course runs for a user, ordered by sequence.
// Demo runs are excluded: a Demo-run enrollment must never contribute to a
// participant's schedule or progression figures.
func (p *ProgressCalculator) loadEnrolledRuns(userID int64) ([]models.CourseRun, error) {
	rows, err := p.db.Query(`
		SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date,
		       cr.weeks, cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
		       cre.sequence
		FROM course_runs cr
		JOIN course_run_enrollments cre ON cre.course_run_id = cr.id
		WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'demo'
		ORDER BY cre.sequence ASC`, userID, p.course.ID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var runs []models.CourseRun
	for rows.Next() {
		var cr models.CourseRun
		var excludedJSON string
		var seq int
		if err := rows.Scan(
			&cr.ID, &cr.CourseID, &cr.Title, &cr.StartDate, &cr.EndDate,
			&cr.Weeks, &excludedJSON, &cr.TestDateCount, &cr.EnrollmentOpen,
			&seq,
		); err != nil {
			return nil, err
		}
		_ = json.Unmarshal([]byte(excludedJSON), &cr.ExcludedWeeks)
		runs = append(runs, cr)
	}
	return runs, rows.Err()
}

// buildSchedule computes a map from overallWeek (1-indexed) to the Sunday date of that week.
// It also returns phantomWeeks so callers can compute projectedTotalWeeks.
func buildSchedule(runs []models.CourseRun, numRequired int) (weekToDate map[int]time.Time, realWeeks int, phantomWeeks int) {
	berlin, _ := time.LoadLocation("Europe/Berlin")

	// Truncate runs if more than required
	if len(runs) > numRequired {
		runs = runs[:numRequired]
	}

	weekToDate = make(map[int]time.Time)
	overallWeek := 0

	for _, run := range runs {
		startDate, err := time.ParseInLocation("2006-01-02", run.StartDate, berlin)
		if err != nil {
			continue
		}

		// Find first Sunday >= startDate
		weekday := int(startDate.Weekday()) // 0=Sunday
		daysUntilSunday := (7 - weekday) % 7
		firstSunday := startDate.AddDate(0, 0, daysUntilSunday)

		for weekNum := 1; weekNum <= run.Weeks; weekNum++ {
			if run.ExcludedWeeks.Contains(weekNum) {
				continue
			}
			overallWeek++
			// Sunday of this week = firstSunday + (weekNum-1)*7 days
			sunday := firstSunday.AddDate(0, 0, (weekNum-1)*7)
			// Set to 23:59:59 Berlin time
			due := time.Date(sunday.Year(), sunday.Month(), sunday.Day(), 23, 59, 59, 0, berlin)
			weekToDate[overallWeek] = due
		}
	}

	realWeeks = overallWeek
	phantomWeeks = 0

	if len(runs) < numRequired && len(runs) > 0 {
		missingRuns := numRequired - len(runs)
		effectiveWeeksOfFirstRun := runs[0].Weeks - len(runs[0].ExcludedWeeks)
		phantomWeeks = missingRuns * effectiveWeeksOfFirstRun
	}

	return weekToDate, realWeeks, phantomWeeks
}

// computeUnitDueDates returns a map from unit.ID to *time.Time (nil if no due date).
func computeUnitDueDates(units []models.Unit, weekToDate map[int]time.Time, projectedTotalWeeks int, pace string) map[int64]*time.Time {
	result := make(map[int64]*time.Time)
	n := len(units)
	if n == 0 {
		return result
	}

	for i, unit := range units {
		var dueWeek int
		if pace == "marathon" {
			dueWeek = int(math.Ceil(float64(i+1) * float64(projectedTotalWeeks) / float64(n)))
		} else {
			// sprint and normal
			dueWeek = int(math.Floor(float64(i)*float64(projectedTotalWeeks)/float64(n))) + 1
		}

		if d, ok := weekToDate[dueWeek]; ok {
			t := d
			result[unit.ID] = &t
		} else {
			result[unit.ID] = nil
		}
	}

	return result
}

// unitStatus computes the status of a unit given its due date and progress.
func unitStatus(progress *models.UnitProgress, dueDate *time.Time, now time.Time) string {
	if progress != nil && progress.FinishedAt != nil {
		if dueDate != nil && progress.FinishedAt.After(*dueDate) {
			return StatusCompletedLate
		}
		return StatusCompleted
	}
	if progress != nil && progress.StartedAt != nil {
		if dueDate != nil && now.After(*dueDate) {
			return StatusBehind
		}
		return StatusInProgress
	}
	// Not started
	if dueDate == nil || now.Before(*dueDate) {
		return StatusNotYetDue
	}
	return StatusNotStarted
}

// testStatus computes the status of a test given its due date, registration, and result.
//
// Attendance is authoritative. A recorded absence is treated exactly as a test
// the student did not take: not yet due before its due date and overdue after,
// whatever else is stored against the result. A pass-or-fail decision stored
// without an attendance is therefore never reported as passed or failed.
//
// A test the student registered for or attended but for which no pass-or-fail
// decision has been recorded is awaiting a grade — never failed and never
// overdue, even after its due date has passed. A test is Failed only when the
// student attended and a failing result was actually recorded.
func testStatus(reg *models.TestRegistration, result *models.TestResult, testDate *models.TestDate, dueDate *time.Time, now time.Time) string {
	if reg == nil {
		// Never registered: unchanged.
		if dueDate == nil || now.Before(*dueDate) {
			return StatusNotYetDue
		}
		return StatusOverdue
	}
	if result == nil {
		// Registered, nothing recorded: awaiting a grade.
		return StatusRegisteredNotGraded
	}
	if !result.Attended {
		// Recorded as absent: the test was not taken.
		if dueDate == nil || now.Before(*dueDate) {
			return StatusNotYetDue
		}
		return StatusOverdue
	}
	if result.Passed == nil {
		// Attended, no pass-or-fail decision recorded yet.
		return StatusRegisteredNotGraded
	}
	if *result.Passed {
		if dueDate != nil && testDate != nil && testDate.ScheduledAt.After(*dueDate) {
			return StatusPassedLate
		}
		return StatusPassedOnTime
	}
	// Attended and recorded as failing.
	return StatusFailed
}

// ComputeUnitsWithStatus computes full status info for all units for a user.
func (p *ProgressCalculator) ComputeUnitsWithStatus(userID int64, pace string) ([]UnitWithStatus, error) {
	// Load units
	units, err := p.loadUnits()
	if err != nil {
		return nil, err
	}

	// Load enrolled runs
	runs, err := p.loadEnrolledRuns(userID)
	if err != nil {
		return nil, err
	}

	numRequired := p.course.NumRunsForPace(pace)
	weekToDate, realWeeks, phantomWeeks := buildSchedule(runs, numRequired)
	projectedTotalWeeks := realWeeks + phantomWeeks

	dueDates := computeUnitDueDates(units, weekToDate, projectedTotalWeeks, pace)

	// Load unit progress for user
	progressMap, err := p.loadUnitProgressMap(userID)
	if err != nil {
		return nil, err
	}

	now := time.Now()
	result := make([]UnitWithStatus, len(units))
	for i, unit := range units {
		prog := progressMap[unit.ID]
		due := dueDates[unit.ID]
		status := unitStatus(prog, due, now)
		result[i] = UnitWithStatus{
			Unit:     unit,
			DueDate:  due,
			Progress: prog,
			Status:   status,
		}
	}
	return result, nil
}

// ComputeUnitDetail computes status for a single unit with goals and materials.
func (p *ProgressCalculator) ComputeUnitDetail(userID, unitID int64, pace string) (*UnitWithStatus, error) {
	units, err := p.loadUnits()
	if err != nil {
		return nil, err
	}

	var targetIdx int = -1
	for i, u := range units {
		if u.ID == unitID {
			targetIdx = i
			break
		}
	}
	if targetIdx == -1 {
		return nil, nil
	}

	runs, err := p.loadEnrolledRuns(userID)
	if err != nil {
		return nil, err
	}

	numRequired := p.course.NumRunsForPace(pace)
	weekToDate, realWeeks, phantomWeeks := buildSchedule(runs, numRequired)
	projectedTotalWeeks := realWeeks + phantomWeeks
	dueDates := computeUnitDueDates(units, weekToDate, projectedTotalWeeks, pace)

	progressMap, err := p.loadUnitProgressMap(userID)
	if err != nil {
		return nil, err
	}

	unit := units[targetIdx]
	prog := progressMap[unit.ID]
	due := dueDates[unit.ID]
	now := time.Now()
	status := unitStatus(prog, due, now)

	// Load goals
	goals, err := p.loadGoalsWithStatus(userID, unitID)
	if err != nil {
		return nil, err
	}

	// Load materials
	materials, err := p.loadMaterials(unitID)
	if err != nil {
		return nil, err
	}

	allGoalsAchieved := true
	for _, g := range goals {
		if !g.Achieved {
			allGoalsAchieved = false
			break
		}
	}

	return &UnitWithStatus{
		Unit:             unit,
		DueDate:          due,
		Progress:         prog,
		Status:           status,
		LearningGoals:    goals,
		Materials:        materials,
		AllGoalsAchieved: allGoalsAchieved || len(goals) == 0,
	}, nil
}

// ComputeTestsWithStatus computes full test status for all tests in the course for a user.
func (p *ProgressCalculator) ComputeTestsWithStatus(userID int64, pace string) ([]TestWithStatus, error) {
	units, err := p.loadUnits()
	if err != nil {
		return nil, err
	}

	runs, err := p.loadEnrolledRuns(userID)
	if err != nil {
		return nil, err
	}

	numRequired := p.course.NumRunsForPace(pace)
	weekToDate, realWeeks, phantomWeeks := buildSchedule(runs, numRequired)
	projectedTotalWeeks := realWeeks + phantomWeeks
	dueDates := computeUnitDueDates(units, weekToDate, projectedTotalWeeks, pace)

	// Build unitID → dueDate map
	unitDueDateByID := make(map[int64]*time.Time)
	for _, u := range units {
		unitDueDateByID[u.ID] = dueDates[u.ID]
	}

	// Load tests
	tests, err := p.loadTests()
	if err != nil {
		return nil, err
	}

	// Load user's test registrations (most recent per test)
	regMap, resultMap, testDateMap, err := p.loadTestRegistrationData(userID)
	if err != nil {
		return nil, err
	}

	now := time.Now()
	result := make([]TestWithStatus, len(tests))
	for i, test := range tests {
		dueDate := unitDueDateByID[test.AfterUnitID]
		reg := regMap[test.ID]
		var res *models.TestResult
		var td *models.TestDate
		if reg != nil {
			res = resultMap[reg.ID]
			td = testDateMap[reg.TestDateID]
		}
		status := testStatus(reg, res, td, dueDate, now)
		result[i] = TestWithStatus{
			Test:         test,
			DueDate:      dueDate,
			Registration: reg,
			Result:       res,
			TestDate:     td,
			Status:       status,
		}
	}
	return result, nil
}

// NextNotPassedTest returns the lowest-numbered test of the course for which the
// user has no recorded passing result, or nil when the user has passed every
// test. A passing result is one where the participant attended and was graded as
// having passed. A test that was failed, missed, or is merely registered-for or
// ungraded does not count as passed, so it can still be the next one. Passing
// results recorded against a Demo-run test date are ignored, matching how Demo
// runs are excluded from every other progress figure.
func (p *ProgressCalculator) NextNotPassedTest(userID int64) (*models.Test, error) {
	var t models.Test
	err := p.db.QueryRow(`
		SELECT t.id, t.course_id, t.running_number, t.title, t.description, t.after_unit_id
		FROM tests t
		WHERE t.course_id = ?
		  AND NOT EXISTS (
			SELECT 1
			FROM test_registrations tr
			JOIN test_results res ON res.test_registration_id = tr.id
			JOIN test_dates td ON td.id = tr.test_date_id
			JOIN course_runs cr ON cr.id = td.course_run_id
			WHERE tr.user_id = ?
			  AND tr.test_id = t.id
			  AND res.attended = 1
			  AND res.passed = 1
			  AND cr.status != 'demo'
		  )
		ORDER BY t.running_number ASC
		LIMIT 1`, p.course.ID, userID).Scan(
		&t.ID, &t.CourseID, &t.RunningNumber, &t.Title, &t.Description, &t.AfterUnitID)
	if err == sql.ErrNoRows {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &t, nil
}

// CountFailedTests returns the number of tests the user attended and was
// recorded as failing. A test is failed only when both hold: the student
// attended and a failing result was recorded. Ungraded tests and tests the
// student was absent from never count, and a failed count does not rise merely
// because a test's due date has passed with nothing graded.
func (p *ProgressCalculator) CountFailedTests(userID int64, pace string) (int, error) {
	tests, err := p.ComputeTestsWithStatus(userID, pace)
	if err != nil {
		return 0, err
	}
	n := 0
	for _, t := range tests {
		if t.Status == StatusFailed {
			n++
		}
	}
	return n, nil
}

// RunMetrics holds the per-participant figures a course-run overview derives
// from the participant's whole history in the course.
type RunMetrics struct {
	// TotalFailedSittings is the number of times the participant attended a
	// test of the course and was graded as failing, across every non-Demo run
	// they were ever enrolled in. Failing the same test twice counts twice, and
	// a failure stays counted even when the test is later passed.
	TotalFailedSittings int
	// NextTestID is the ID of the participant's next not-yet-passed test, or 0
	// when they have passed every test of the course.
	NextTestID int64
	// OpenFailures is the number of failed sittings of the participant's next
	// test, or nil when they have no next test (they have passed everything).
	// It is 0 when the next test exists but has never been failed.
	OpenFailures *int
	// DaysSinceLastAttended is the number of whole days since the participant
	// last attended a test of the course, or nil when they have never attended
	// one. A no-show is not an attendance.
	DaysSinceLastAttended *int
	// HasFutureRegistration reports whether any of the participant's test
	// registrations is for a test date still in the future. A registration for
	// a date already in the past does not count.
	HasFutureRegistration bool
}

// ComputeRunMetrics derives the per-participant figures shown on a course-run
// overview. Every figure is computed over the participant's entire history in
// the course — every non-Demo run they are or were enrolled in — matching how
// the number of course runs and the "next test" are already read.
func (p *ProgressCalculator) ComputeRunMetrics(userID int64, now time.Time) (*RunMetrics, error) {
	m := &RunMetrics{}

	// Total failed sittings: attended and graded as failing, whole history.
	err := p.db.QueryRow(`
		SELECT COUNT(*)
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		JOIN test_dates td ON td.id = tr.test_date_id
		JOIN course_runs cr ON cr.id = td.course_run_id
		WHERE tr.user_id = ? AND t.course_id = ?
		  AND res.attended = 1 AND res.passed = 0
		  AND cr.status != 'demo'`,
		userID, p.course.ID).Scan(&m.TotalFailedSittings)
	if err != nil {
		return nil, err
	}

	// Next test, and open failures (failed sittings of exactly that test).
	next, err := p.NextNotPassedTest(userID)
	if err != nil {
		return nil, err
	}
	if next != nil {
		m.NextTestID = next.ID
		var openFailures int
		err := p.db.QueryRow(`
			SELECT COUNT(*)
			FROM test_results res
			JOIN test_registrations tr ON tr.id = res.test_registration_id
			JOIN test_dates td ON td.id = tr.test_date_id
			JOIN course_runs cr ON cr.id = td.course_run_id
			WHERE tr.user_id = ? AND tr.test_id = ?
			  AND res.attended = 1 AND res.passed = 0
			  AND cr.status != 'demo'`,
			userID, next.ID).Scan(&openFailures)
		if err != nil {
			return nil, err
		}
		m.OpenFailures = &openFailures
	}

	// Days since the most recent attended test.
	var lastAttended time.Time
	err = p.db.QueryRow(`
		SELECT td.scheduled_at
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN test_dates td ON td.id = tr.test_date_id
		JOIN tests t ON t.id = tr.test_id
		JOIN course_runs cr ON cr.id = td.course_run_id
		WHERE tr.user_id = ? AND t.course_id = ?
		  AND res.attended = 1
		  AND cr.status != 'demo'
		ORDER BY td.scheduled_at DESC
		LIMIT 1`, userID, p.course.ID).Scan(&lastAttended)
	if err == nil {
		days := int(now.Sub(lastAttended) / (24 * time.Hour))
		m.DaysSinceLastAttended = &days
	} else if err != sql.ErrNoRows {
		return nil, err
	}

	// Registered ahead: any registration for an upcoming test date.
	var futureRegistrations int
	err = p.db.QueryRow(`
		SELECT COUNT(*)
		FROM test_registrations tr
		JOIN test_dates td ON td.id = tr.test_date_id
		JOIN course_runs cr ON cr.id = td.course_run_id
		WHERE tr.user_id = ? AND cr.course_id = ?
		  AND td.scheduled_at > ?
		  AND cr.status != 'demo'`,
		userID, p.course.ID, now).Scan(&futureRegistrations)
	if err != nil {
		return nil, err
	}
	m.HasFutureRegistration = futureRegistrations > 0

	return m, nil
}

// ParticipantStatus computes the overall RAG status for a participant.
func (p *ProgressCalculator) ParticipantStatus(userID int64, pace string) (string, error) {
	units, err := p.ComputeUnitsWithStatus(userID, pace)
	if err != nil {
		return ParticipantGreen, err
	}
	tests, err := p.ComputeTestsWithStatus(userID, pace)
	if err != nil {
		return ParticipantGreen, err
	}

	now := time.Now()
	overdueUnits := 0
	for _, u := range units {
		if u.DueDate != nil && !now.Before(*u.DueDate) && u.Progress != nil && u.Progress.FinishedAt == nil {
			overdueUnits++
		} else if u.DueDate != nil && !now.Before(*u.DueDate) && u.Progress == nil {
			overdueUnits++
		}
	}

	overdueTests := 0
	for _, t := range tests {
		due := t.DueDate
		if due == nil {
			continue
		}
		if now.Before(*due) {
			continue
		}
		// Overdue if not registered with a passing result
		if t.Registration == nil {
			overdueTests++
			continue
		}
		if t.Result == nil || t.Result.Passed == nil || !*t.Result.Passed {
			overdueTests++
		}
	}

	if overdueUnits >= 4 || overdueTests >= 2 {
		return ParticipantRed, nil
	}
	if overdueUnits >= 2 || overdueTests >= 1 {
		return ParticipantYellow, nil
	}
	return ParticipantGreen, nil
}

// loadUnits loads all units for the course ordered by running_number.
func (p *ProgressCalculator) loadUnits() ([]models.Unit, error) {
	rows, err := p.db.Query(`
		SELECT id, course_id, running_number, title, created_at, updated_at
		FROM units WHERE course_id = ? ORDER BY running_number ASC`, p.course.ID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var units []models.Unit
	for rows.Next() {
		var u models.Unit
		if err := rows.Scan(&u.ID, &u.CourseID, &u.RunningNumber, &u.Title, &u.CreatedAt, &u.UpdatedAt); err != nil {
			return nil, err
		}
		units = append(units, u)
	}
	return units, rows.Err()
}

// loadTests loads all tests for the course ordered by running_number.
func (p *ProgressCalculator) loadTests() ([]models.Test, error) {
	rows, err := p.db.Query(`
		SELECT id, course_id, running_number, title, description, after_unit_id
		FROM tests WHERE course_id = ? ORDER BY running_number ASC`, p.course.ID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var tests []models.Test
	for rows.Next() {
		var t models.Test
		if err := rows.Scan(&t.ID, &t.CourseID, &t.RunningNumber, &t.Title, &t.Description, &t.AfterUnitID); err != nil {
			return nil, err
		}
		tests = append(tests, t)
	}
	return tests, rows.Err()
}

// loadUnitProgressMap returns a map from unitID to UnitProgress for a user.
func (p *ProgressCalculator) loadUnitProgressMap(userID int64) (map[int64]*models.UnitProgress, error) {
	rows, err := p.db.Query(`
		SELECT id, user_id, unit_id, started_at, finished_at
		FROM unit_progress
		WHERE user_id = ? AND unit_id IN (SELECT id FROM units WHERE course_id = ?)`,
		userID, p.course.ID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	result := make(map[int64]*models.UnitProgress)
	for rows.Next() {
		var up models.UnitProgress
		if err := rows.Scan(&up.ID, &up.UserID, &up.UnitID, &up.StartedAt, &up.FinishedAt); err != nil {
			return nil, err
		}
		copy := up
		result[up.UnitID] = &copy
	}
	return result, rows.Err()
}

// loadGoalsWithStatus loads learning goals for a unit with achieved status for user.
func (p *ProgressCalculator) loadGoalsWithStatus(userID, unitID int64) ([]LearningGoalWithStatus, error) {
	rows, err := p.db.Query(`
		SELECT lg.id, lg.unit_id, lg.description, lg.display_order,
		       CASE WHEN lgp.id IS NOT NULL THEN 1 ELSE 0 END as achieved
		FROM learning_goals lg
		LEFT JOIN learning_goal_progress lgp ON lgp.learning_goal_id = lg.id AND lgp.user_id = ?
		WHERE lg.unit_id = ?
		ORDER BY lg.display_order ASC, lg.id ASC`, userID, unitID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var goals []LearningGoalWithStatus
	for rows.Next() {
		var g LearningGoalWithStatus
		var achieved int
		if err := rows.Scan(&g.Goal.ID, &g.Goal.UnitID, &g.Goal.Description, &g.Goal.DisplayOrder, &achieved); err != nil {
			return nil, err
		}
		g.Achieved = achieved == 1
		goals = append(goals, g)
	}
	return goals, rows.Err()
}

// loadMaterials loads materials for a unit.
func (p *ProgressCalculator) loadMaterials(unitID int64) ([]models.Material, error) {
	rows, err := p.db.Query(`
		SELECT id, unit_id, title, link, category, material_type, skill_level, display_order
		FROM materials WHERE unit_id = ?
		ORDER BY display_order ASC, id ASC`, unitID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var materials []models.Material
	for rows.Next() {
		var m models.Material
		if err := rows.Scan(&m.ID, &m.UnitID, &m.Title, &m.Link, &m.Category, &m.MaterialType, &m.SkillLevel, &m.DisplayOrder); err != nil {
			return nil, err
		}
		materials = append(materials, m)
	}
	return materials, rows.Err()
}

// loadTestRegistrationData loads the most recent registration per test, plus results and test dates.
func (p *ProgressCalculator) loadTestRegistrationData(userID int64) (
	regMap map[int64]*models.TestRegistration,
	resultMap map[int64]*models.TestResult,
	testDateMap map[int64]*models.TestDate,
	err error,
) {
	regMap = make(map[int64]*models.TestRegistration)
	resultMap = make(map[int64]*models.TestResult)
	testDateMap = make(map[int64]*models.TestDate)

	// Load registrations (most recent per test). Registrations tied to a test
	// date in a Demo run are excluded so a Demo-run result never leaks into a
	// participant's progress figures.
	rows, err := p.db.Query(`
		SELECT tr.id, tr.user_id, tr.test_id, tr.test_date_id, tr.registered_at
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		JOIN test_dates td ON td.id = tr.test_date_id
		JOIN course_runs cr ON cr.id = td.course_run_id
		WHERE tr.user_id = ? AND t.course_id = ? AND cr.status != 'demo'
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
		var score sql.NullFloat64
		scanErr := p.db.QueryRow(`
			SELECT id, test_registration_id, attended, score, passed, notes, recorded_at, recorded_by_id
			FROM test_results WHERE test_registration_id = ?`, regID).Scan(
			&res.ID, &res.TestRegistrationID, &res.Attended, &score, &res.Passed,
			&res.Notes, &res.RecordedAt, &res.RecordedByID,
		)
		if scanErr == nil {
			if score.Valid {
				s := score.Float64
				res.Score = &s
			}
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
}

// WeekEntry represents a single week in the course run schedule grid.
type WeekEntry struct {
	WeekNum    int
	Date       time.Time
	IsExcluded bool
	TestDates  []models.TestDate
}

// BuildCourseRunSchedule builds the week grid for a course run.
func BuildCourseRunSchedule(run models.CourseRun, testDates []models.TestDate) ([]WeekEntry, error) {
	berlin, _ := time.LoadLocation("Europe/Berlin")

	startDate, err := time.ParseInLocation("2006-01-02", run.StartDate, berlin)
	if err != nil {
		return nil, err
	}

	weekday := int(startDate.Weekday())
	daysUntilSunday := (7 - weekday) % 7
	firstSunday := startDate.AddDate(0, 0, daysUntilSunday)

	// Build testDate lookup by week
	tdByDate := make(map[string][]models.TestDate)
	for _, td := range testDates {
		key := td.ScheduledAt.In(berlin).Format("2006-01-02")
		tdByDate[key] = append(tdByDate[key], td)
	}

	var weeks []WeekEntry
	for weekNum := 1; weekNum <= run.Weeks; weekNum++ {
		sunday := firstSunday.AddDate(0, 0, (weekNum-1)*7)
		key := sunday.Format("2006-01-02")
		we := WeekEntry{
			WeekNum:    weekNum,
			Date:       sunday,
			IsExcluded: run.ExcludedWeeks.Contains(weekNum),
			TestDates:  tdByDate[key],
		}
		weeks = append(weeks, we)
	}
	return weeks, nil
}
