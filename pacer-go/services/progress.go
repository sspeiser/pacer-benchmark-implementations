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

// loadEnrolledRuns returns enrolled course runs for a user, ordered by
// sequence. Demo runs are excluded: an enrollment made in a Demo run must not
// contribute to the schedule or any progress figure.
func (p *ProgressCalculator) loadEnrolledRuns(userID int64) ([]models.CourseRun, error) {
	rows, err := p.db.Query(`
		SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date,
		       cr.weeks, cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
		       cre.sequence
		FROM course_runs cr
		JOIN course_run_enrollments cre ON cre.course_run_id = cr.id
		WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'DEMO'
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
// A test is failed only when the student attended and a failing result was
// recorded. Attendance is authoritative: a recorded absence is a test the
// student did not take (not yet due / overdue, never failed). A test that was
// registered or attended but has no pass-or-fail decision yet is awaiting a
// grade — never failed and never overdue.
func testStatus(reg *models.TestRegistration, result *models.TestResult, testDate *models.TestDate, dueDate *time.Time, now time.Time) string {
	// A recorded absence is treated exactly as a test the student has not
	// taken, whatever else is stored against it.
	if result != nil && !result.Attended {
		if dueDate == nil || now.Before(*dueDate) {
			return StatusNotYetDue
		}
		return StatusOverdue
	}
	if reg == nil {
		if dueDate == nil || now.Before(*dueDate) {
			return StatusNotYetDue
		}
		return StatusOverdue
	}
	if result != nil && result.Passed != nil {
		if *result.Passed {
			if dueDate != nil && testDate != nil && testDate.ScheduledAt.After(*dueDate) {
				return StatusPassedLate
			}
			return StatusPassedOnTime
		}
		return StatusFailed
	}
	return StatusRegisteredNotGraded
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

	// Load the user's registrations and results, aggregated by test number
	// across every run (most recent registration per test, effective result per test).
	regMap, resultMap, resultDateMap, regDateMap, err := p.loadTestRegistrationData(userID)
	if err != nil {
		return nil, err
	}

	now := time.Now()
	result := make([]TestWithStatus, len(tests))
	for i, test := range tests {
		dueDate := unitDueDateByID[test.AfterUnitID]
		reg := regMap[test.ID]
		res := resultMap[test.ID]
		var td *models.TestDate
		if res != nil {
			td = resultDateMap[test.ID]
		} else if reg != nil {
			td = regDateMap[test.ID]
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

// loadTestRegistrationData loads the user's registrations, results and test
// dates for the course's tests, aggregated by test number across every run:
// a result recorded in one run and a result recorded in another both count
// toward the same progress. Only an attended result decides the outcome: an
// attended pass beats a failure recorded elsewhere, and a failure beats a
// mere absence. regMap and regDateMap are keyed by test ID for the most recent
// registration; resultMap and resultDateMap by test ID for the effective
// result.
func (p *ProgressCalculator) loadTestRegistrationData(userID int64) (
	regMap map[int64]*models.TestRegistration,
	resultMap map[int64]*models.TestResult,
	resultDateMap map[int64]*models.TestDate,
	regDateMap map[int64]*models.TestDate,
	err error,
) {
	regMap = make(map[int64]*models.TestRegistration)
	resultMap = make(map[int64]*models.TestResult)
	resultDateMap = make(map[int64]*models.TestDate)
	regDateMap = make(map[int64]*models.TestDate)

	// Load all registrations, most recent per test first.
	rows, err := p.db.Query(`
		SELECT tr.id, tr.user_id, tr.test_id, tr.test_date_id, tr.registered_at
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		WHERE tr.user_id = ? AND t.course_id = ?
		ORDER BY tr.registered_at DESC, tr.id DESC`, userID, p.course.ID)
	if err != nil {
		return
	}
	defer rows.Close()

	regByID := make(map[int64]*models.TestRegistration)
	regsByTest := make(map[int64][]int64)
	var testDateIDs []int64
	for rows.Next() {
		var r models.TestRegistration
		if err = rows.Scan(&r.ID, &r.UserID, &r.TestID, &r.TestDateID, &r.RegisteredAt); err != nil {
			return
		}
		copy := r
		regByID[r.ID] = &copy
		regsByTest[r.TestID] = append(regsByTest[r.TestID], r.ID)
		testDateIDs = append(testDateIDs, r.TestDateID)
		// Keep most recent per test (rows arrive most recent first).
		if _, exists := regMap[r.TestID]; !exists {
			regMap[r.TestID] = regByID[r.ID]
		}
	}
	if err = rows.Err(); err != nil {
		return
	}

	// Load results for all of the user's registrations, most recent first.
	resultsByReg := make(map[int64]*models.TestResult)
	resRows, err := p.db.Query(`
		SELECT res.id, res.test_registration_id, res.attended, res.percentage, res.passed,
		       res.notes, res.recorded_at, res.recorded_by_id
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE tr.user_id = ? AND t.course_id = ?
		ORDER BY res.recorded_at DESC, res.id DESC`, userID, p.course.ID)
	if err != nil {
		return
	}
	defer resRows.Close()

	for resRows.Next() {
		var res models.TestResult
		var pct sql.NullFloat64
		var passed sql.NullInt64
		if err = resRows.Scan(&res.ID, &res.TestRegistrationID, &res.Attended, &pct, &passed,
			&res.Notes, &res.RecordedAt, &res.RecordedByID); err != nil {
			return
		}
		if pct.Valid {
			p := pct.Float64
			res.Percentage = &p
		}
		if passed.Valid {
			b := passed.Int64 == 1
			res.Passed = &b
		}
		copy := res
		resultsByReg[res.TestRegistrationID] = &copy
	}
	if err = resRows.Err(); err != nil {
		return
	}

	// Aggregate by test number across every run. Attendance is authoritative:
	// only an attended result decides the outcome, and an attended pass beats
	// a failure recorded elsewhere. A failure beats a mere absence; an
	// attended test with no decision yet stands above an absence; otherwise
	// the most recent record stands (an absence, i.e. a test not taken).
	for testID, regIDs := range regsByTest {
		var pass, fail, attendedUngraded, absent *models.TestResult
		for _, regID := range regIDs {
			res, ok := resultsByReg[regID]
			if !ok {
				continue
			}
			if !res.Attended {
				if absent == nil {
					absent = res
				}
				continue
			}
			switch {
			case res.Passed != nil && *res.Passed:
				pass = res
			case res.Passed != nil && fail == nil:
				fail = res
			case attendedUngraded == nil:
				attendedUngraded = res
			}
			if pass != nil {
				break
			}
		}
		var effective *models.TestResult
		switch {
		case pass != nil:
			effective = pass
		case fail != nil:
			effective = fail
		case attendedUngraded != nil:
			effective = attendedUngraded
		default:
			effective = absent
		}
		// A test with a registration but no result at all has no effective
		// result: leave it out of the map, as before.
		if effective != nil {
			resultMap[testID] = effective
		}
	}

	// Load test dates and attach them to the registrations.
	testDateByID := make(map[int64]*models.TestDate)
	for _, tdID := range testDateIDs {
		if _, loaded := testDateByID[tdID]; loaded {
			continue
		}
		var td models.TestDate
		scanErr := p.db.QueryRow(`
			SELECT id, course_run_id, scheduled_at, registration_deadline
			FROM test_dates WHERE id = ?`, tdID).Scan(
			&td.ID, &td.CourseRunID, &td.ScheduledAt, &td.RegistrationDeadline,
		)
		if scanErr != nil {
			continue
		}
		copy := td
		testDateByID[tdID] = &copy
	}

	for testID, res := range resultMap {
		if reg, ok := regByID[res.TestRegistrationID]; ok {
			if td, ok := testDateByID[reg.TestDateID]; ok {
				resultDateMap[testID] = td
			}
		}
	}
	for testID, reg := range regMap {
		if td, ok := testDateByID[reg.TestDateID]; ok {
			regDateMap[testID] = td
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
