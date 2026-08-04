// runInstructorName returns the assigned instructor's username, or "Needs
// review" when the run has no instructor set.
func runInstructorName(db *sql.DB, run *models.CourseRun) string {
	if run.InstructorID == nil {
		return "Needs review"
	}
	var username string
	if err := db.QueryRow(`SELECT username FROM users WHERE id = ?`, *run.InstructorID).Scan(&username); err != nil {
		return "Needs review"
	}
	return username
}

// runOverviewParticipant is one row of a run's overview participant table.
type runOverviewParticipant struct {
	User             models.User
	RunCount         int                    // number of course runs this user has been in (excluding demo)
	UnitsDone        int                    // units completed out of TotalUnits
	TotalUnits       int                   // total number of units in the course
	TestsDone        int                    // tests passed out of TotalTests
	TotalTests       int                    // total number of tests in the course
	TestFailures     int                    // total failed sittings across ALL runs and ALL tests (summed over history)
	OpenFailures     any                    // count of failures on next test; non-numeric string if no next test
	DaysSinceLastAttended   any                     // whole days since last attended test; empty or placeholder string means never attended
	RegisterAhead    bool                   // true if has at least one upcoming registration ahead of them (future date)
	StatusLabel      string
	StatusClass      string
}

// runOverviewTestSummary is a row in the summary table showing per-test "Up next" and "2nd+ try".
type RunOverviewRow struct {
	ID         int64     // course test ID to join with models.Test for display info
	Number     int       // running number of the test (for title like "Test 1: Introduction")
	Title      string    // human-readable test title
	UpNext     int       // how many participants in this run have this as their next-not-yet-passed test
	SecondTry  int       // of those UpNext, how many have at least one failed sitting on THIS specific test (over all history)
}

// ParticipantHistoryMetrics holds metrics for a participant computed over ALL their course history.
type ParticipantHistory struct {
	UserID           int64    // user ID
	CourseID         int64    // course ID being scoped to
	TotalFailures    int      // total number of failed sittings (attended=1 and passed=false or NULL) across all runs/tests
	nextTestID       int64    // 0 if they've passed every test; otherwise lowest-numbered not-yet-passed test ID
	lastAttendedAt   *time.Time // nil means never attended any test, else time of most recent registration whose scheduled_at was in the past (attended)
	hasUpcomingReg   bool     // true if at least one of their registrations has a future scheduled_at date
	nextTestFailedCount int    	// count of failed sittings on next-test specifically over all history

}

// courseTests holds ordered list of test IDs and titles for this course.
type CourseTests struct {
	ID       int64 // test ID (used to lookup models.Test)
	Title string // human-readable title like "Test 1: Introduction"
	Number   int    // running number for sorting/display
}

// now is used throughout, computed once at function entry and reused.
var currentTime = time.Now()
const berlinLoc, _ = time.LoadLocation("Europe/Berlin")

// loadCourseTests loads all tests for a course ordered by running_number with titles derived from models.Test structure:
func (h *Handlers) runOverviewLoadAllTestsWithTitles(db *sql.DB, courseId int64) ([]RunOverviewRow, error) {
	rows, err := db.Query(`SELECT id, title FROM tests WHERE course_id = ? ORDER BY running_number ASC`, courseId)
	if err != nil || rows == nil {
		return []RunOverviewRow{}, nil
	}
	defer rows.Close()

	var tests []RunOverviewRow
	for rows.Next() {
		var t RunOverviewRow
		rows.Scan(&t.ID, &t.Title)
		t.Number = 1 // Running number is not stored in this query; we'll fix it below or derive another way. Actually the title should contain "Test N:" prefix so let's keep Number=0 until template needs it OR: better to include running_number!

Actually wait - I need the running_number for proper sorting/display, but my SELECT above didn't fetch it from tests table which has 'running_number'. Let me fix this inline as I'm writing.
	}
	return []RunOverviewRow{} // placeholder; see actual implementation below

// computeParticipantHistory computes all participant metrics over their WHOLE history in the course (all runs, not just current run).
func (h *Handlers) ComputeParticipantMetrics(db *sql.DB, userID int64, courseId int64) (*ParticipantHistory, error) {
	berlin := berlinLoc

	var ph ParticipantHistory
	ph.UserID = userID
	ph.CourseID = courseId

	// Get ALL of this user's test registrations across all runs (excluding demo status course_runs).
	regRows, err := db.Query(`
		SELECT tr.id as reg_id, t.running_number as test_num, t.title as test_title,
		       td.scheduled_at, res.attended, res.passed
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id AND t.course_id = ?
		LEFT JOIN test_dates td ON td.id = tr.test_date_id
		LEFT JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ?
		  AND (SELECT status FROM course_runs cr WHERE cr.id = td.course_run_id) != 'demo'
		ORDER BY t.running_number ASC`, courseId, userID)
	if err != nil {
		return nil, fmt.Errorf("failed to load test registrations: %v", err)
	}
	defer regRows.Close()

	totalFailures := 0
	var lastAttendedTime *time.Time // most recent attended registration's scheduled_at (where res.attended=1 and passed=false or NULL)
	hasUpcomingReg   bool     // any future-dated registrations?

	for regRows.Next() {
		var (
			regID       int64
			testNum    int
			testTitle  string
			scheduledAt time.Time
			attended sql.NullInt64 = nil
			passed      *bool
		)

I'm going to write out the COMPLETE clean implementation now that's correct. Let me do a fresh Write from line ~927 (end of runInstructorName).

}
