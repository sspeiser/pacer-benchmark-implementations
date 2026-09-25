package services

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"math"
	"strings"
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
	StatusPendingGrade         = "PENDING_GRADE"
	StatusAbsentOverdue        = "ABSENT_OVERDUE"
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
func (p *ProgressCalculator) loadEnrolledRuns(userID int64) ([]models.CourseRun, error) {
	rows, err := p.db.Query(`
		SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date,
		       cr.weeks, cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
		       cre.sequence
		FROM course_runs cr
		JOIN course_run_enrollments cre ON cre.course_run_id = cr.id
		WHERE cre.user_id = ? AND cr.course_id = ?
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
func testStatus(reg *models.TestRegistration, result *models.TestResult, testDate *models.TestDate, dueDate *time.Time, now time.Time) string {
	if reg == nil {
		// Never registered: not yet due or overdue
		if dueDate == nil || now.Before(*dueDate) {
			return StatusNotYetDue
		}
		return StatusOverdue
	}

	// Student is registered. Check if a result exists.
	if result != nil {
		if !result.Attended {
			// Absent (or has result but not marked attended = treated as not taken).
			// Attendance is authoritative: not taken, so no pass/fail applies.
			if dueDate != nil && now.After(*dueDate) {
				return StatusAbsentOverdue
			}
			return StatusNotYetDue
		}

		// Attended = true. Now check pass/fail.
		if result.Passed == nil {
			// No pass/fail recorded yet — pending grade (not failed, not overdue).
			return StatusPendingGrade
		}
		if *result.Passed {
			// Passed — on time or late.
			if dueDate != nil && testDate != nil && testDate.ScheduledAt.After(*dueDate) {
				return StatusPassedLate
			}
			return StatusPassedOnTime
		}
		// Attended and explicitly graded as fail.
		return StatusFailed
	}

	// Registered but no result recorded yet — pending grade (not overdue).
	return StatusPendingGrade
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

// loadTestRegistrationData loads the best registration per test, plus results and test dates.
// For cross-run correctness: when a user has registrations for the same test across runs,
// we prefer a registration that has a result over one that does not. If multiple have
// results, we take the most recent; if none have results, we take the most recent registration.
func (p *ProgressCalculator) loadTestRegistrationData(userID int64) (
	regMap map[int64]*models.TestRegistration,
	resultMap map[int64]*models.TestResult,
	testDateMap map[int64]*models.TestDate,
	err error,
) {
	regMap = make(map[int64]*models.TestRegistration)
	resultMap = make(map[int64]*models.TestResult)
	testDateMap = make(map[int64]*models.TestDate)

	// Collect all registrations first, grouped by test_id.
	type regEntry struct {
		Reg       models.TestRegistration
		HasResult int
	}
	allRegs := make(map[int64][]regEntry)

	rows, err := p.db.Query(`
		SELECT tr.id, tr.user_id, tr.test_id, tr.test_date_id, tr.registered_at,
		       CASE WHEN res.id IS NOT NULL THEN 1 ELSE 0 END as has_result
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		LEFT JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND t.course_id = ?
		ORDER BY tr.registered_at DESC`, userID, p.course.ID)
	if err != nil {
		return
	}
	defer rows.Close()

	for rows.Next() {
		var r models.TestRegistration
		var hasResult int
		if err = rows.Scan(&r.ID, &r.UserID, &r.TestID, &r.TestDateID, &r.RegisteredAt, &hasResult); err != nil {
			return
		}
		allRegs[r.TestID] = append(allRegs[r.TestID], regEntry{Reg: r, HasResult: hasResult})
	}
	if err = rows.Err(); err != nil {
		return
	}

	// Pick the best registration per test.
	var chosenRegIDs []int64
	var chosenTestDateIDs []int64
	for testID, entries := range allRegs {
		// Prefer first entry with a result; if none have results, take the first (most recent).
		var chosen regEntry
		for _, e := range entries {
			if e.HasResult == 1 {
				chosen = e
				break
			}
		}
		if chosen.Reg.ID == 0 {
			chosen = entries[0]
		}
		copyReg := chosen.Reg
		regMap[testID] = &copyReg
		chosenRegIDs = append(chosenRegIDs, chosen.Reg.ID)
		chosenTestDateIDs = append(chosenTestDateIDs, chosen.Reg.TestDateID)
	}

	// Load results for chosen registrations
	for _, regID := range chosenRegIDs {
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
	for _, tdID := range chosenTestDateIDs {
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

// RunParticipantStats holds per-participant figures for a single run's overview.
type RunParticipantStats struct {
	UserID      int64
	Username    string
	Email       string
	UnitsDone   int
	TotalUnits  int
	TestsDone   int
	TotalTests  int
	Failed      int
	CourseRuns  int // Number of course runs the participant is enrolled in (cross-run)
	NextUnit    string // "Unit N: title" or "" if none
	NextTest    string // "Test N: title" or "" if none
	Status      string // GREEN, YELLOW, RED
}

// GetRunEnrolledUserIDs returns the user IDs enrolled in a specific course run.
// Excludes staff-role users and demo-run enrollments (requirement 6).
func (p *ProgressCalculator) GetRunEnrolledUserIDs(runID int64) ([]int64, error) {
	rows, err := p.db.Query(`
		SELECT cre.user_id FROM course_run_enrollments cre
		JOIN users u ON u.id = cre.user_id
		JOIN course_runs cr ON cr.id = cre.course_run_id
		WHERE cre.course_run_id = ? AND u.is_staff = 0 AND cr.status != 'demo'
		ORDER BY cre.user_id`, runID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var ids []int64
	for rows.Next() {
		var id int64
		if err := rows.Scan(&id); err != nil {
			return nil, err
		}
		ids = append(ids, id)
	}
	return ids, rows.Err()
}

// getUserCourseRunCount returns the number of non-demo course runs a user is enrolled in.
func (p *ProgressCalculator) getUserCourseRunCount(userID int64) int {
	var count int
	err := p.db.QueryRow(`
		SELECT COUNT(*) FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		WHERE cre.user_id = ? AND cr.status != 'demo'`, userID).Scan(&count)
	if err != nil {
		return 0
	}
	return count
}

// loadCrossRunTestResults loads test results aggregated by test ID across all runs
// the user is enrolled in. It returns a map from testID to (hasResult, passed).
func (p *ProgressCalculator) loadCrossRunTestResults(userID int64) (map[int64]*models.TestResult, error) {
	resultMap := make(map[int64]*models.TestResult)

	// Get all course_run_ids the user is enrolled in for this course
	runRows, err := p.db.Query(`
		SELECT cre.course_run_id FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		WHERE cre.user_id = ? AND cr.course_id = ?`, userID, p.course.ID)
	if err != nil {
		return resultMap, err
	}
	defer runRows.Close()

	var runIDs []int64
	for runRows.Next() {
		var rid int64
		if err := runRows.Scan(&rid); err != nil {
			continue
		}
		runIDs = append(runIDs, rid)
	}

	if len(runIDs) == 0 {
		return resultMap, nil
	}

	// Build placeholders for IN clause
	placeholders := make([]string, len(runIDs))
	args := make([]any, len(runIDs)+1)
	args[0] = userID
	for i, rid := range runIDs {
		placeholders[i] = "?"
		args[i+1] = rid
	}

	query := fmt.Sprintf(`
		SELECT tr.id, tr.test_id, res.id, res.attended, res.percentage, res.passed, res.notes, res.recorded_at, res.recorded_by_id
		FROM test_registrations tr
		JOIN test_dates td ON td.id = tr.test_date_id
		LEFT JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND td.course_run_id IN (%s)
		ORDER BY tr.registered_at DESC`, strings.Join(placeholders, ","))

	rows, err := p.db.Query(query, args...)
	if err != nil {
		return resultMap, err
	}
	defer rows.Close()

	for rows.Next() {
		var regID, testID int64
		var regTestResultID sql.NullInt64
		var attended sql.NullInt64
		var percentage sql.NullFloat64
		var passed sql.NullInt64
		var notes sql.NullString
		var recordedAt sql.NullTime
		var recordedByID sql.NullInt64

		if err := rows.Scan(&regID, &testID, &regTestResultID, &attended, &percentage, &passed, &notes, &recordedAt, &recordedByID); err != nil {
			continue
		}

		// Only keep the most recent per test (first encountered due to ORDER BY)
		if _, exists := resultMap[testID]; exists {
			continue
		}

		res := &models.TestResult{
			ID:                 regID,
			TestRegistrationID: regID,
		}
		if attended.Valid {
			res.Attended = attended.Int64 == 1
		}
		if percentage.Valid {
			pct := percentage.Float64
			res.Percentage = &pct
		}
		if passed.Valid {
			p := passed.Int64 == 1
			res.Passed = &p
		}
		if notes.Valid {
			res.Notes = notes.String
		}
		resultMap[testID] = res
	}

	return resultMap, nil
}

// ComputeRunParticipantStats computes per-participant progress figures for a run overview.
// Test results are aggregated across all runs the participant is enrolled in (cross-run).
func (p *ProgressCalculator) ComputeRunParticipantStats(userID int64, runID int64) (*RunParticipantStats, error) {
	stats := &RunParticipantStats{
		UserID: userID,
	}

	// Load user info
	err := p.db.QueryRow(`SELECT username, email FROM users WHERE id = ?`, userID).Scan(&stats.Username, &stats.Email)
	if err != nil {
		return nil, err
	}

	// Get the run to determine pace: look up the course_user for this user in the course
	var pace string
	err = p.db.QueryRow(`SELECT cu.pace FROM course_users cu WHERE cu.user_id = ? AND cu.course_id = ?`,
		userID, p.course.ID).Scan(&pace)
	if err != nil {
		return nil, err
	}

	// Build schedule for just this one run to compute due dates
	var run models.CourseRun
	var excludedJSON string
	err = p.db.QueryRow(`
		SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks, test_date_count
		FROM course_runs WHERE id = ?`, runID).Scan(
		&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.EndDate,
		&run.Weeks, &excludedJSON, &run.TestDateCount,
	)
	if err != nil {
		return nil, err
	}
	json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)

	singleRuns := []models.CourseRun{run}
	numRequired := p.course.NumRunsForPace(pace)
	weekToDate, realWeeks, phantomWeeks := buildSchedule(singleRuns, numRequired)
	projectedTotalWeeks := realWeeks + phantomWeeks

	// Load units and compute due dates scoped to this run
	units, err := p.loadUnits()
	if err != nil {
		return nil, err
	}
	stats.TotalUnits = len(units)
	dueDates := computeUnitDueDates(units, weekToDate, projectedTotalWeeks, pace)

	// Load unit progress for user
	progressMap, err := p.loadUnitProgressMap(userID)
	if err != nil {
		return nil, err
	}

	now := time.Now()
	stats.NextUnit = ""
	overdueUnitsCount := 0
	for _, unit := range units {
		prog := progressMap[unit.ID]
		if prog != nil && prog.FinishedAt != nil {
			stats.UnitsDone++
		} else if stats.NextUnit == "" {
			stats.NextUnit = fmt.Sprintf("Unit %d: %s", unit.RunningNumber, unit.Title)
		}
		due := dueDates[unit.ID]
		if prog == nil || prog.FinishedAt == nil {
			if due != nil && now.After(*due) {
				overdueUnitsCount++
			}
		}
	}

	// Load tests and compute status — test results aggregated across all runs
	tests, err := p.loadTests()
	if err != nil {
		return nil, err
	}
	stats.TotalTests = len(tests)

	// Build test due dates from unit due dates (tests are after specific units)
	testDueDateByID := make(map[int64]*time.Time)
	for _, u := range units {
		testDueDateByID[u.ID] = dueDates[u.ID]
	}

	// Cross-run test results aggregated by test number
	crossRunResults, err := p.loadCrossRunTestResults(userID)
	if err != nil {
		return nil, err
	}

	stats.NextTest = ""
	overdueTestsCount := 0
	for _, test := range tests {
		due := testDueDateByID[test.AfterUnitID]
		res := crossRunResults[test.ID]

		// A test is "done" only when attended and a pass/fail was recorded.
		hasResult := res != nil && res.Attended && res.Passed != nil
		if hasResult {
			stats.TestsDone++
			// Failed means attended AND graded as fail.
			if !*res.Passed {
				stats.Failed++
			}
		} else if stats.NextTest == "" {
			stats.NextTest = fmt.Sprintf("Test %d: %s", test.RunningNumber, test.Title)
		}

		// Overdue check — use cross-run result.
		// A pending-grade test (registered but no pass/fail) is NOT overdue.
		if due != nil && now.After(*due) {
			if res == nil || !res.Attended {
				// Never registered, or absent — counts as overdue
				overdueTestsCount++
			} else if res.Passed == nil || !*res.Passed {
				// Attended but not graded (pending grade) — NOT overdue per spec.
				// Attended and failed — overdue.
				if res.Passed != nil && !*res.Passed {
					overdueTestsCount++
				}
			}
		}
	}

	// Compute RAG status
	if overdueUnitsCount >= 4 || overdueTestsCount >= 2 {
		stats.Status = ParticipantRed
	} else if overdueUnitsCount >= 2 || overdueTestsCount >= 1 {
		stats.Status = ParticipantYellow
	} else {
		stats.Status = ParticipantGreen
	}

	// Course runs count (non-demo)
	stats.CourseRuns = p.getUserCourseRunCount(userID)

	return stats, nil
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
