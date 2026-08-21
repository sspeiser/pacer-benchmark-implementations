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
	"pacer/services"
)

// RunParticipantRow is one participant on a course run's overview, with the
// per-participant figures computed against the course.
type RunParticipantRow struct {
	User           models.User
	CourseUser     models.CourseUser
	Name           string             // "First Last" when set, otherwise the username
	CourseRuns     int                // number of (non-Demo) runs the participant is enrolled in
	MoveCandidates []models.CourseRun // runs to move to (enrollments page only)
	UnitsDone      int
	TotalUnits     int
	TestsDone      int
	TotalTests     int
	Failed         int // total failed sittings (attended + graded failing), over whole history
	FailedByTest   map[int64]int
	HasNextTest    bool
	NextTestID     int64
	OpenFailed     int // failed sittings of the participant's next test
	HasAttended    bool
	LastAttendedDaysAgo int
	RegisteredAhead bool // has at least one registration for a future date
	NextUnit       string
	NextTest       string
	Status         string // GREEN, YELLOW or RED
}

// NextTestSummaryRow is one row of the run's next-test summary: for one
// course test, how many of this run's participants have it up next, and of
// those how many are on a second-or-later try (at least one failed sitting).
type NextTestSummaryRow struct {
	Label     string
	UpNext    int
	SecondTry int
}

// parseStoredTime parses a datetime as stored in the database (RFC3339 from
// the Go driver, or plain date/datetime strings written by other paths).
func parseStoredTime(s string) (time.Time, bool) {
	layouts := []string{time.RFC3339, "2006-01-02 15:04:05", "2006-01-02T15:04:05", "2006-01-02 15:04", "2006-01-02"}
	for _, layout := range layouts {
		if t, err := time.Parse(layout, s); err == nil {
			return t, true
		}
	}
	return time.Time{}, false
}

// wholeDaysSince returns the number of whole days between the two instants,
// counted on Berlin calendar days.
func wholeDaysSince(then, now time.Time) int {
	berlin, _ := time.LoadLocation("Europe/Berlin")
	a := then.In(berlin)
	b := now.In(berlin)
	a = time.Date(a.Year(), a.Month(), a.Day(), 0, 0, 0, 0, time.UTC)
	b = time.Date(b.Year(), b.Month(), b.Day(), 0, 0, 0, 0, time.UTC)
	days := int(b.Sub(a).Hours() / 24)
	if days < 0 {
		days = 0
	}
	return days
}

// myActiveRuns returns the Active runs of the course that the given user is
// the assigned instructor of, for the sidebar navigation.
func myActiveRuns(db *sql.DB, courseID, userID int64) []models.CourseRun {
	rows, err := db.Query(`
		SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks,
		       test_date_count, enrollment_open, semester, study_program, course_level,
		       instructor_id, status
		FROM course_runs
		WHERE course_id = ? AND instructor_id = ? AND UPPER(status) = 'ACTIVE'
		ORDER BY id ASC`, courseID, userID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var runs []models.CourseRun
	for rows.Next() {
		var cr models.CourseRun
		var excludedJSON string
		if err := rows.Scan(
			&cr.ID, &cr.CourseID, &cr.Title, &cr.StartDate, &cr.EndDate,
			&cr.Weeks, &excludedJSON, &cr.TestDateCount, &cr.EnrollmentOpen,
			&cr.Semester, &cr.StudyProgram, &cr.CourseLevel,
			&cr.InstructorID, &cr.Status,
		); err != nil {
			continue
		}
		json.Unmarshal([]byte(excludedJSON), &cr.ExcludedWeeks)
		runs = append(runs, cr)
	}
	return runs
}

// withMyRuns adds the signed-in user's Active runs (the ones they are the
// assigned instructor of) to a Data map, for the instructor sidebar section.
func withMyRuns(db *sql.DB, user *models.User, course *models.Course, data map[string]any) map[string]any {
	if data == nil {
		data = map[string]any{}
	}
	data["MyRuns"] = myActiveRuns(db, course.ID, user.ID)
	return data
}

// loadRunParticipants returns the participants enrolled in the run, in course
// order, with per-participant progress figures.
func loadRunParticipants(db *sql.DB, course *models.Course, runID int64) ([]RunParticipantRow, error) {
	rows, err := db.Query(`
		SELECT u.id, u.email, u.username, u.first_name, u.last_name,
		       cu.id, cu.pace, cu.granted_at
		FROM course_run_enrollments cre
		JOIN users u ON u.id = cre.user_id
		JOIN course_users cu ON cu.user_id = cre.user_id AND cu.course_id = ? AND cu.is_participant = 1
		WHERE cre.course_run_id = ?
		  AND u.is_staff = 0
		ORDER BY u.last_name ASC, u.first_name ASC, u.username ASC`, course.ID, runID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var totalUnits, totalTests int
	db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&totalUnits)
	db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id = ?`, course.ID).Scan(&totalTests)

	var participants []RunParticipantRow
	for rows.Next() {
		var p RunParticipantRow
		if err := rows.Scan(
			&p.User.ID, &p.User.Email, &p.User.Username, &p.User.FirstName, &p.User.LastName,
			&p.CourseUser.ID, &p.CourseUser.Pace, &p.CourseUser.GrantedAt,
		); err != nil {
			continue
		}

		populateParticipantFigures(db, course, &p, totalUnits, totalTests)

		participants = append(participants, p)
	}
	return participants, rows.Err()
}

// populateParticipantFigures computes the per-participant progress figures
// for one course — over the participant's whole history across every run —
// and writes them into p. p.User and p.CourseUser must already be set.
func populateParticipantFigures(db *sql.DB, course *models.Course, p *RunParticipantRow, totalUnits, totalTests int) {
	name := strings.TrimSpace(p.User.FirstName + " " + p.User.LastName)
	if name != "" {
		p.Name = name
	} else {
		p.Name = p.User.Username
	}
	p.TotalUnits = totalUnits
	p.TotalTests = totalTests

	// Unit figures
	db.QueryRow(`
		SELECT COUNT(*) FROM unit_progress up
		JOIN units u ON u.id = up.unit_id AND u.course_id = ?
		WHERE up.user_id = ? AND up.finished_at IS NOT NULL`,
		course.ID, p.User.ID).Scan(&p.UnitsDone)

	// Test figures, aggregated by test number across every run the
	// participant is enrolled in; results recorded through a Demo run's
	// test dates never count toward a real run's figures.
	db.QueryRow(`
		SELECT COUNT(DISTINCT tr.test_id)
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id AND t.course_id = ?
		JOIN test_dates td ON td.id = tr.test_date_id
		JOIN course_runs cr ON cr.id = td.course_run_id
		JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND UPPER(cr.status) <> 'DEMO'`, course.ID, p.User.ID).Scan(&p.TestsDone)
	// Failed: every failed sitting — each attendance the participant made
	// that was graded as failing. Failing the same test twice counts twice,
	// and a failure that was later passed still counts.
	p.FailedByTest = make(map[int64]int)
	fRows, fErr := db.Query(`
		SELECT tr.test_id, COUNT(*)
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id AND t.course_id = ?
		JOIN test_dates td ON td.id = tr.test_date_id
		JOIN course_runs cr ON cr.id = td.course_run_id
		JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND UPPER(cr.status) <> 'DEMO' AND res.attended = 1 AND res.passed = 0
		GROUP BY tr.test_id`, course.ID, p.User.ID)
	if fErr == nil {
		for fRows.Next() {
			var testID int64
			var n int
			if fRows.Scan(&testID, &n) == nil {
				p.FailedByTest[testID] = n
				p.Failed += n
			}
		}
		fRows.Close()
	}

	// Course runs: how many runs the participant is enrolled in, read the
	// same regardless of which run's overview is open. Demo-run
	// enrollments are excluded so they never change a real run's figures.
	db.QueryRow(`
		SELECT COUNT(*)
		FROM course_run_enrollments cre
		JOIN course_runs cr ON cr.id = cre.course_run_id
		WHERE cre.user_id = ? AND cr.course_id = ? AND UPPER(cr.status) <> 'DEMO'`,
		p.User.ID, course.ID).Scan(&p.CourseRuns)

	// Next unit: earliest unit not yet finished
	var nextUnitNum int
	var nextUnitTitle string
	err := db.QueryRow(`
		SELECT u.running_number, u.title FROM units u
		WHERE u.course_id = ?
		AND u.id NOT IN (
			SELECT up.unit_id FROM unit_progress up
			JOIN units u2 ON u2.id = up.unit_id AND u2.course_id = ?
			WHERE up.user_id = ? AND up.finished_at IS NOT NULL
		)
		ORDER BY u.running_number ASC LIMIT 1`,
		course.ID, course.ID, p.User.ID).Scan(&nextUnitNum, &nextUnitTitle)
	if err == nil {
		p.NextUnit = fmt.Sprintf("Unit %d: %s", nextUnitNum, nextUnitTitle)
	}

	// Next test: earliest test without a passing result
	var nextTestNum int
	var nextTestTitle string
	err = db.QueryRow(`
		SELECT t.id, t.running_number, t.title FROM tests t
		WHERE t.course_id = ?
		AND NOT EXISTS (
			SELECT 1 FROM test_registrations tr
			JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.user_id = ? AND tr.test_id = t.id AND res.passed = 1
		)
		ORDER BY t.running_number ASC LIMIT 1`, course.ID, p.User.ID).Scan(&p.NextTestID, &nextTestNum, &nextTestTitle)
	if err == nil {
		p.HasNextTest = true
		p.OpenFailed = p.FailedByTest[p.NextTestID]
		p.NextTest = fmt.Sprintf("Test %d: %s", nextTestNum, nextTestTitle)
	}

	// Last attended test (a no-show does not count): whole days before it.
	var lastAttended sql.NullString
	db.QueryRow(`
		SELECT MAX(td.scheduled_at)
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id AND t.course_id = ?
		JOIN test_dates td ON td.id = tr.test_date_id
		JOIN course_runs cr ON cr.id = td.course_run_id
		JOIN test_results res ON res.test_registration_id = tr.id
		WHERE tr.user_id = ? AND UPPER(cr.status) <> 'DEMO' AND res.attended = 1`,
		course.ID, p.User.ID).Scan(&lastAttended)
	if lastAttended.Valid {
		if t, ok := parseStoredTime(lastAttended.String); ok {
			p.HasAttended = true
			p.LastAttendedDaysAgo = wholeDaysSince(t, time.Now())
		}
	}

	// Registered ahead: at least one registration for a date still in the future.
	var aheadCount int
	db.QueryRow(`
		SELECT COUNT(*)
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id AND t.course_id = ?
		JOIN test_dates td ON td.id = tr.test_date_id
		WHERE tr.user_id = ? AND julianday(td.scheduled_at) > julianday('now')`,
		course.ID, p.User.ID).Scan(&aheadCount)
	p.RegisteredAhead = aheadCount > 0

	// Overall RAG status
	status, err := services.NewProgressCalculator(db, *course).ParticipantStatus(p.User.ID, p.CourseUser.Pace)
	if err != nil {
		status = services.ParticipantGreen
	}
	p.Status = status
}

// participantLabel is the identifier used in user-facing messages: the
// username (falling back to the email if none is set).
func participantLabel(u models.User) string {
	if u.Username != "" {
		return u.Username
	}
	return u.Email
}

// CourseRunOverview shows a run's overview: the participants enrolled in
// exactly this run, with per-participant progress figures.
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

		run, ok := loadRunForCourse(db, runID, course.ID)
		if !ok {
			http.NotFound(w, r)
			return
		}

		instructorName := ""
		if run.InstructorID != nil {
			var username string
			err := db.QueryRow(`SELECT username FROM users WHERE id = ?`, *run.InstructorID).Scan(&username)
			if err == nil {
				instructorName = username
			}
		}

		participants, err := loadRunParticipants(db, course, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		// Next-test summary: for each course test (in order), how many of this
		// run's participants have it up next, and of those how many have at
		// least one failed sitting of it (a second-or-later try).
		summary := []NextTestSummaryRow{}
		tRows, err := db.Query(`
			SELECT id, running_number, title FROM tests
			WHERE course_id = ? ORDER BY running_number ASC`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		type testEntry struct {
			id    int64
			label string
		}
		var tests []testEntry
		for tRows.Next() {
			var te testEntry
			var num int
			var title string
			if tRows.Scan(&te.id, &num, &title) != nil {
				continue
			}
			te.label = fmt.Sprintf("Test %d: %s", num, title)
			tests = append(tests, te)
		}
		tRows.Close()
		for _, te := range tests {
			row := NextTestSummaryRow{Label: te.label}
			for _, part := range participants {
				if part.NextTestID != te.id {
					continue
				}
				row.UpNext++
				if part.FailedByTest[te.id] > 0 {
					row.SecondTry++
				}
			}
			summary = append(summary, row)
		}

		// CSV export
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="run_%d_participants.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Name", "Email", "Units Done", "Total Units", "Tests Done", "Total Tests", "Failed", "Next Unit", "Next Test", "Status"})
			for _, p := range participants {
				cw.Write([]string{
					p.Name, p.User.Email,
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.TestsDone), strconv.Itoa(p.TotalTests),
					strconv.Itoa(p.Failed),
					p.NextUnit, p.NextTest,
					participantStatusLabel(p.Status),
				})
			}
			cw.Flush()
			return
		}

		tmpl.Render(w, "courses/course_run_overview.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: withMyRuns(db, user, course, map[string]any{
				"Run":            run,
				"InstructorName": instructorName,
				"Participants":   participants,
				"NextTestSummary": summary,
			}),
		})
	}
}

// participantStatusLabel renders the RAG code as the participant badge text.
func participantStatusLabel(status string) string {
	switch status {
	case services.ParticipantGreen:
		return "On track"
	case services.ParticipantYellow:
		return "Behind"
	default:
		return "At risk"
	}
}

// loadMoveCandidates returns the course's runs that the given user is not
// already enrolled in (the "Move to another run" destinations).
func loadMoveCandidates(db *sql.DB, courseID, userID int64) []models.CourseRun {
	rows, err := db.Query(`
		SELECT id, course_id, title, start_date, end_date, weeks, excluded_weeks,
		       test_date_count, enrollment_open, semester, study_program, course_level,
		       instructor_id, status
		FROM course_runs
		WHERE course_id = ?
		AND NOT EXISTS (
			SELECT 1 FROM course_run_enrollments cre
			WHERE cre.user_id = ? AND cre.course_run_id = course_runs.id
		)
		ORDER BY id ASC`, courseID, userID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var runs []models.CourseRun
	for rows.Next() {
		var cr models.CourseRun
		var excludedJSON string
		if err := rows.Scan(
			&cr.ID, &cr.CourseID, &cr.Title, &cr.StartDate, &cr.EndDate,
			&cr.Weeks, &excludedJSON, &cr.TestDateCount, &cr.EnrollmentOpen,
			&cr.Semester, &cr.StudyProgram, &cr.CourseLevel,
			&cr.InstructorID, &cr.Status,
		); err != nil {
			continue
		}
		json.Unmarshal([]byte(excludedJSON), &cr.ExcludedWeeks)
		runs = append(runs, cr)
	}
	return runs
}

// enrollmentChangeMsg is the user-facing explanation shown to anyone who
// may view a run's enrollments but not change them.
const enrollmentChangeMsg = "Only instructors can change enrollments."

// canChangeEnrollments reports whether the user may create or edit a course
// run, or enroll, move or remove participants: a course instructor or a
// staff user.
func canChangeEnrollments(user *models.User, cu *models.CourseUser) bool {
	return user.IsStaff || (cu != nil && cu.IsInstructor)
}

// courseForMember loads the course and the user's course-user row, writing
// a 404 for an unknown course and a 403 when the user has no involvement
// in the course at all (not participant, not instructor, not staff).
func courseForMember(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil
	}
	if cu == nil || (!cu.IsParticipant && !cu.IsInstructor) {
		http.Error(w, "forbidden", http.StatusForbidden)
		return nil, nil
	}
	return course, cu
}

// refuseEnrollmentChange sends a course member back to the given page with
// the standard explanation for why enrollment changes are refused.
func refuseEnrollmentChange(w http.ResponseWriter, r *http.Request, redirectPath string) {
	SetFlash(w, FlashMessage{Type: "error", Message: enrollmentChangeMsg})
	http.Redirect(w, r, redirectPath, http.StatusFound)
}

// CourseRunEnrollments shows the participants enrolled in a run and the
// enroll/remove controls for managing that roster. Any course member may
// view the roster; only a course instructor (or staff user) sees the
// enroll, move and remove controls.
func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := courseForMember(w, r, db, slug)
		if course == nil {
			return
		}
		canManage := canChangeEnrollments(user, cu)

		run, ok := loadRunForCourse(db, runID, course.ID)
		if !ok {
			http.NotFound(w, r)
			return
		}

		enrolled, err := loadRunParticipants(db, course, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		// Move destinations per participant: every other run of the course the
		// participant is not already enrolled in.
		for i := range enrolled {
			enrolled[i].MoveCandidates = loadMoveCandidates(db, course.ID, enrolled[i].User.ID)
		}

		// Candidates: course participants not already in this run.
		rows, err := db.Query(`
			SELECT cu.id, u.id, u.username, u.email, u.first_name, u.last_name
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.is_participant = 1
			AND NOT EXISTS (
				SELECT 1 FROM course_run_enrollments cre
				WHERE cre.user_id = cu.user_id AND cre.course_run_id = ?
			)
			ORDER BY u.last_name ASC, u.first_name ASC, u.username ASC`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type Candidate struct {
			CourseUserID int64
			User         models.User
		}
		var candidates []Candidate
		for rows.Next() {
			var c Candidate
			if err := rows.Scan(&c.CourseUserID, &c.User.ID, &c.User.Username, &c.User.Email,
				&c.User.FirstName, &c.User.LastName); err != nil {
				continue
			}
			candidates = append(candidates, c)
		}

		tmpl.Render(w, "courses/course_run_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: withMyRuns(db, user, course, map[string]any{
				"Run":        run,
				"Enrolled":   enrolled,
				"Candidates": candidates,
				"CanManage":  canManage,
			}),
		})
	}
}

// RunEnrollPost enrolls a course participant (selected by course-user id) in
// the run.
func RunEnrollPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		redirectPath := "/courses/" + slug + "/instructor/courseruns/" + r.PathValue("id") + "/enrollments"

		course, cu := courseForMember(w, r, db, slug)
		if course == nil {
			return
		}
		if !canChangeEnrollments(user, cu) {
			refuseEnrollmentChange(w, r, redirectPath)
			return
		}

		var run models.CourseRun
		if err := db.QueryRow(`SELECT id, course_id, title FROM course_runs WHERE id = ? AND course_id = ?`,
			runID, course.ID).Scan(&run.ID, &run.CourseID, &run.Title); err != nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		cuIDStr := r.FormValue("course_user_id")
		var cuID int64
		if _, err := strconv.ParseInt(cuIDStr, 10, 64); err != nil || cuIDStr == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "Choose a participant to enroll."})
			http.Redirect(w, r, redirectPath, http.StatusFound)
			return
		}
		cuID, _ = strconv.ParseInt(cuIDStr, 10, 64)

		var userID int64
		err := db.QueryRow(`
			SELECT user_id FROM course_users
			WHERE id = ? AND course_id = ? AND is_participant = 1`, cuID, course.ID).Scan(&userID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, redirectPath, http.StatusFound)
			return
		}

		var targetUser models.User
		if err := db.QueryRow(`SELECT id, email, username FROM users WHERE id = ?`, userID).
			Scan(&targetUser.ID, &targetUser.Email, &targetUser.Username); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, redirectPath, http.StatusFound)
			return
		}

		var already int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			userID, runID).Scan(&already)
		if already > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already enrolled in %s.", participantLabel(targetUser), run.Title)})
			http.Redirect(w, r, redirectPath, http.StatusFound)
			return
		}

		var seq int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id IN (SELECT id FROM course_runs WHERE course_id = ?)`,
			userID, course.ID).Scan(&seq)

		if _, err := db.Exec(`
			INSERT INTO course_run_enrollments (user_id, course_run_id, sequence)
			VALUES (?, ?, ?)`, userID, runID, seq+1); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll the participant in the run."})
			http.Redirect(w, r, redirectPath, http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", participantLabel(targetUser), run.Title)})
		http.Redirect(w, r, redirectPath, http.StatusFound)
	}
}

// RunMovePost moves a participant from this run to another run of the same
// course. Recorded test results are keyed against test registrations (not
// against the run's enrollment), so they are left intact by the move.
func RunMovePost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		targetUserID, _ := strconv.ParseInt(r.PathValue("userID"), 10, 64)
		redirectPath := "/courses/" + slug + "/instructor/courseruns/" + r.PathValue("id") + "/enrollments"

		course, cu := courseForMember(w, r, db, slug)
		if course == nil {
			return
		}
		if !canChangeEnrollments(user, cu) {
			refuseEnrollmentChange(w, r, redirectPath)
			return
		}

		var run models.CourseRun
		if err := db.QueryRow(`SELECT id, course_id, title FROM course_runs WHERE id = ? AND course_id = ?`,
			runID, course.ID).Scan(&run.ID, &run.CourseID, &run.Title); err != nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		targetRunIDStr := r.FormValue("target_run_id")
		targetRunID, parseErr := strconv.ParseInt(targetRunIDStr, 10, 64)
		if targetRunIDStr == "" || parseErr != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Choose a run to move the participant to."})
			http.Redirect(w, r, redirectPath, http.StatusFound)
			return
		}
		if targetRunID == runID {
			SetFlash(w, FlashMessage{Type: "error", Message: "Choose a run other than the participant's current one."})
			http.Redirect(w, r, redirectPath, http.StatusFound)
			return
		}

		var targetRun models.CourseRun
		if err := db.QueryRow(`SELECT id, course_id, title FROM course_runs WHERE id = ? AND course_id = ?`,
			targetRunID, course.ID).Scan(&targetRun.ID, &targetRun.CourseID, &targetRun.Title); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Target run not found."})
			http.Redirect(w, r, redirectPath, http.StatusFound)
			return
		}

		var targetUser models.User
		if err := db.QueryRow(`SELECT id, email, username FROM users WHERE id = ?`, targetUserID).
			Scan(&targetUser.ID, &targetUser.Email, &targetUser.Username); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, redirectPath, http.StatusFound)
			return
		}

		var enrolled int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			targetUserID, runID).Scan(&enrolled)
		if enrolled == 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is not enrolled in %s.", participantLabel(targetUser), run.Title)})
			http.Redirect(w, r, redirectPath, http.StatusFound)
			return
		}

		var already int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			targetUserID, targetRunID).Scan(&already)
		if already > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already enrolled in %s.", participantLabel(targetUser), targetRun.Title)})
			http.Redirect(w, r, redirectPath, http.StatusFound)
			return
		}

		tx, err := db.Begin()
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer tx.Rollback()

		var seq int
		tx.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id IN (SELECT id FROM course_runs WHERE course_id = ?)`,
			targetUserID, course.ID).Scan(&seq)

		if _, err := tx.Exec(`
			INSERT INTO course_run_enrollments (user_id, course_run_id, sequence)
			VALUES (?, ?, ?)`, targetUserID, targetRunID, seq+1); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not move the participant to the run."})
			http.Redirect(w, r, redirectPath, http.StatusFound)
			return
		}
		if _, err := tx.Exec(`DELETE FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			targetUserID, runID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not move the participant to the run."})
			http.Redirect(w, r, redirectPath, http.StatusFound)
			return
		}
		if err := tx.Commit(); err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s to %s.", participantLabel(targetUser), targetRun.Title)})
		http.Redirect(w, r, redirectPath, http.StatusFound)
	}
}

// RunRemovePost removes a participant from the run.
func RunRemovePost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		targetUserID, _ := strconv.ParseInt(r.PathValue("userID"), 10, 64)
		redirectPath := "/courses/" + slug + "/instructor/courseruns/" + r.PathValue("id") + "/enrollments"

		course, cu := courseForMember(w, r, db, slug)
		if course == nil {
			return
		}
		if !canChangeEnrollments(user, cu) {
			refuseEnrollmentChange(w, r, redirectPath)
			return
		}

		var run models.CourseRun
		if err := db.QueryRow(`SELECT id, course_id, title FROM course_runs WHERE id = ? AND course_id = ?`,
			runID, course.ID).Scan(&run.ID, &run.CourseID, &run.Title); err != nil {
			http.NotFound(w, r)
			return
		}

		var enrolled int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			targetUserID, runID).Scan(&enrolled)

		var targetUser models.User
		if err := db.QueryRow(`SELECT id, email, username FROM users WHERE id = ?`, targetUserID).
			Scan(&targetUser.ID, &targetUser.Email, &targetUser.Username); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, redirectPath, http.StatusFound)
			return
		}

		if enrolled == 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is not enrolled in %s.", participantLabel(targetUser), run.Title)})
			http.Redirect(w, r, redirectPath, http.StatusFound)
			return
		}

		if _, err := db.Exec(`DELETE FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			targetUserID, runID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not remove the participant from the run."})
			http.Redirect(w, r, redirectPath, http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", participantLabel(targetUser), run.Title)})
		http.Redirect(w, r, redirectPath, http.StatusFound)
	}
}
