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
		if dueDate == nil || now.Before(*dueDate) {
			return StatusNotYetDue
		}
		return StatusOverdue
	}
	if result != nil {
		if result.Passed != nil && *result.Passed {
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

// loadTestRegistrationData loads the best registration per test across all
// course runs a user has been enrolled in. "Best" means: registrations with
// results are preferred, and among those, passed results rank highest. This
// enables cross-run progress aggregation — a participant who passed test 1 in
// run X and test 2 in run Y shows both as passed regardless of which run's
// overview is open.
func (p *ProgressCalculator) loadTestRegistrationData(userID int64) (
	regMap map[int64]*models.TestRegistration,
	resultMap map[int64]*models.TestResult,
	testDateMap map[int64]*models.TestDate,
	err error,
) {
	regMap = make(map[int64]*models.TestRegistration)
	resultMap = make(map[int64]*models.TestResult)
	testDateMap = make(map[int64]*models.TestDate)

	// Load registrations per test, ordered so the best result comes first:
	// 1. Passed results (res.passed = 1)
	// 2. Other results with a grade/res exists (res.passed = 0 or res.attended = 1)
	// 3. Any registration that has a test_result row (even if ungraded)
	// 4. Fall back to most recent registration date
	rows, err := p.db.Query(`
		SELECT tr.id, tr.user_id, tr.test_id, tr.test_date_id, tr.registered_at
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		LEFT JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND t.course_id = ?
		ORDER BY
			COALESCE(res.passed, 0) DESC,
			CASE WHEN res.id IS NOT NULL THEN COALESCE(res.passed, 0) ELSE 0 END DESC,
			tr.registered_at DESC`, userID, p.course.ID)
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
		// Only keep best per test (first one wins due to ordering)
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
}

// RunParticipantStats holds per-participant figures for a single run's overview.
type RunParticipantStats struct {
	UserID         int64
	Username       string
	Email          string
	UnitsDone      int
	TotalUnits     int
	TestsDone      int
	TotalTests     int
	Failed         int
	CourseRunsCount int // number of non-demo course runs the user is enrolled in
	NextUnit       string // "Unit N: title" or "" if none
	NextTest       string // "Test N: title" or "" if none
	Status         string // GREEN, YELLOW, RED
}

// GetCrossRunUserIDs returns all non-staff user IDs who have at least one
// non-demo enrollment in the course. For a specific run (runID != 0), it
// further filters to users enrolled in that run, excluding users who only
// have demo enrollments across all of their enrollments.
func (p *ProgressCalculator) GetCrossRunUserIDs(runID int64) ([]int64, error) {
	query := `
		SELECT DISTINCT cre.user_id FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		JOIN users u ON u.id = cre.user_id
		WHERE cr.course_id = ? AND u.is_staff = 0
		  AND cre.user_id IN (
			SELECT cre2.user_id FROM course_run_enrollments cre2
			JOIN course_runs cr2 ON cr2.id = cre2.course_run_id
			WHERE cr2.course_id = ? AND cr2.status != 'demo'
		)`
	args := []any{p.course.ID, p.course.ID}

	if runID != 0 {
		query += ` AND cre.course_run_id = ?`
		args = append(args, runID)
	}

	query += ` ORDER BY cre.user_id`

	rows, err := p.db.Query(query, args...)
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

// GetNonDemoEnrollmentCounts returns the number of non-demo course runs
// each user is enrolled in for this course.
func (p *ProgressCalculator) GetNonDemoEnrollmentCounts(userIDs []int64) (map[int64]int, error) {
	counts := make(map[int64]int)
	if len(userIDs) == 0 {
		return counts, nil
	}

	placeholders := make([]string, len(userIDs))
	args := make([]any, len(userIDs))
	for i, uid := range userIDs {
		placeholders[i] = "?"
		args[i] = uid
	}

	rows, err := p.db.Query(`
		SELECT cre.user_id, COUNT(*) FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		WHERE cre.user_id IN (`+strings.Join(placeholders, ",")+`)
		  AND cr.course_id = ? AND cr.status != 'demo'
		GROUP BY cre.user_id`,
		append(args, p.course.ID)...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	for rows.Next() {
		var uid int64
		var cnt int
		if err := rows.Scan(&uid, &cnt); err != nil {
			return nil, err
		}
		counts[uid] = cnt
	}
	return counts, rows.Err()
}

// GetRunEnrolledUserIDs returns the user IDs enrolled in a specific course run.
func (p *ProgressCalculator) GetRunEnrolledUserIDs(runID int64) ([]int64, error) {
	rows, err := p.db.Query(`
		SELECT cre.user_id FROM course_run_enrollments cre
		WHERE cre.course_run_id = ?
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

// ComputeRunParticipantStats computes per-participant progress figures for a
// single run's overview. Test results are aggregated by test number across
// every run the participant has ever been enrolled in, so the completed and
// failed counts read the same on each run's overview.
func (p *ProgressCalculator) ComputeRunParticipantStats(userID int64, runID int64, courseRunsCount int) (*RunParticipantStats, error) {
	stats := &RunParticipantStats{
		UserID:          userID,
		CourseRunsCount: courseRunsCount,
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

	// Load tests and compute status — cross-run aggregated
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

	// Cross-run: count tests that have any recorded result across all runs
	// Tests done = number of distinct tests with a graded result (passed IS NOT NULL)
	p.db.QueryRow(`
		SELECT COUNT(DISTINCT tr.test_id) FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		LEFT JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND t.course_id = ? AND res.passed IS NOT NULL`,
		userID, p.course.ID).Scan(&stats.TestsDone)

	// Failed = number of distinct tests where the best result is a failure
	// Best result: if any registration has passed=1, it's not failed;
	// otherwise check if any graded result has passed=0
	stats.Failed = 0
	failedRows, ferr := p.db.Query(`
		SELECT DISTINCT tr.test_id FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		LEFT JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND t.course_id = ?
		  AND res.passed IS NOT NULL AND res.passed = 0
		  AND tr.test_id NOT IN (
			SELECT tr2.test_id FROM test_registrations tr2
			LEFT JOIN test_results res2 ON res2.test_registration_id = tr2.id
			WHERE tr2.user_id = ? AND res2.passed = 1
		)`, userID, p.course.ID, userID)
	if ferr == nil {
		defer failedRows.Close()
		for failedRows.Next() {
			stats.Failed++
		}
	}

	// Next test: first test (by running_number) that has no result anywhere
	nextTestRows, nterr := p.db.Query(`
		SELECT t.running_number, t.title FROM tests t
		WHERE t.course_id = ?
		  AND t.id NOT IN (
			SELECT tr.test_id FROM test_registrations tr
			JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.user_id = ?
		  )
		ORDER BY t.running_number ASC LIMIT 1`, p.course.ID, userID)
	if nterr == nil && nextTestRows != nil {
		defer nextTestRows.Close()
		if nextTestRows.Next() {
			var rn int
			var title string
			nextTestRows.Scan(&rn, &title)
			stats.NextTest = fmt.Sprintf("Test %d: %s", rn, title)
		}
		nextTestRows.Close()
	}

	// Cross-run overdue test count for RAG status
	overdueTestsCount := 0
	for _, test := range tests {
		due := testDueDateByID[test.AfterUnitID]
		if due == nil || now.Before(*due) {
			continue
		}
		// Overdue if no passing result exists across all runs
		var hasPassingResult int
		p.db.QueryRow(`
			SELECT COUNT(*) FROM test_registrations tr
			JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.user_id = ? AND tr.test_id = ? AND res.passed = 1`,
			userID, test.ID).Scan(&hasPassingResult)
		if hasPassingResult == 0 {
			overdueTestsCount++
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
