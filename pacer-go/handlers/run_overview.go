package handlers

import (
	"database/sql"
	"encoding/csv"
	"fmt"
	"net/http"
	"strconv"
	"strings"
	"time"

	"pacer/models"
	"pacer/services"
)

// loadMyActiveRuns returns the course's active runs assigned to the given
// instructor, in the same order the run list uses. It feeds the course menu.
func loadMyActiveRuns(db *sql.DB, courseID, instructorID int64) ([]RunLink, error) {
	rows, err := db.Query(`
		SELECT id, title
		FROM course_runs
		WHERE course_id = ? AND instructor_id = ? AND status = 'active'
		ORDER BY (semester IS NULL) ASC, semester DESC,
		         COALESCE(study_program, '') ASC, COALESCE(course_level, '') ASC, id ASC`,
		courseID, instructorID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var runs []RunLink
	for rows.Next() {
		var rl RunLink
		if err := rows.Scan(&rl.ID, &rl.Title); err != nil {
			continue
		}
		runs = append(runs, rl)
	}
	return runs, rows.Err()
}

// loadRunTitle loads a run of the given course (404-ready: error when absent).
func loadRunTitle(db *sql.DB, courseID, runID int64) (string, error) {
	var title string
	err := db.QueryRow(`
		SELECT title FROM course_runs WHERE id = ? AND course_id = ?`,
		runID, courseID).Scan(&title)
	return title, err
}

// runInstructorText returns the run's assigned instructor for display.
// An unset instructor is surfaced as "Needs review".
func runInstructorText(db *sql.DB, run models.CourseRun) string {
	if !run.InstructorID.Valid {
		return "Needs review"
	}
	var username, firstName, lastName sql.NullString
	if err := db.QueryRow(`
		SELECT username, first_name, last_name FROM users WHERE id = ?`,
		run.InstructorID.Int64).Scan(&username, &firstName, &lastName); err != nil {
		return "Needs review"
	}
	if firstName.String != "" || lastName.String != "" {
		return strings.TrimSpace(firstName.String + " " + lastName.String)
	}
	return username.String
}

// --- Run overview ------------------------------------------------------------

// RunParticipantRow is one enrolled participant of a run with their
// per-participant progress figures, scoped to this course.
type RunParticipantRow struct {
	UserID                int64
	Username              string
	Email                 string
	Name                  string
	Pace                  string
	RunCount              int // number of course runs this participant is enrolled in
	UnitsDone             int
	TotalUnits            int
	TestsDone             int
	TotalTests            int
	TestsFailed           int           // total failed sittings (all tests, all runs)
	NextTestID            int64         // 0 when every test is passed
	OpenFailures          int           // failed sittings of the next test; meaningful when NextTestID != 0
	DaysSinceLastAttended sql.NullInt64 // whole days since last attended test; invalid when never attended
	RegisteredAhead       bool          // has at least one registration for a still-future date
	Status                string        // "On track", "Behind" or "At risk"
	StatusClass           string
}

// NextTestSummaryRow is one test of the course with the run's next-test
// distribution for it.
type NextTestSummaryRow struct {
	RunningNumber int
	Title         string
	UpNext        int // participants of this run whose next test is this one
	SecondPlus    int // of those, with at least one failed sitting of it
}

// loadRunParticipants computes the figures shown on a run's overview for
// every user enrolled in that run.
func loadRunParticipants(db *sql.DB, course *models.Course, runID int64) []RunParticipantRow {
	rows, err := db.Query(`
		SELECT u.id, u.username, u.email, u.first_name, u.last_name,
		       COALESCE(cu2.pace, '')
		FROM course_run_enrollments cre
		JOIN users u ON u.id = cre.user_id
		LEFT JOIN course_users cu2 ON cu2.user_id = u.id AND cu2.course_id = ?
		WHERE cre.course_run_id = ? AND u.is_staff = 0
		ORDER BY u.last_name, u.first_name, u.username`, course.ID, runID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var participants []RunParticipantRow
	for rows.Next() {
		var p RunParticipantRow
		var firstName, lastName sql.NullString
		var pace string
		if err := rows.Scan(&p.UserID, &p.Username, &p.Email, &firstName, &lastName, &pace); err != nil {
			continue
		}
		name := strings.TrimSpace(firstName.String + " " + lastName.String)
		if name == "" {
			name = p.Username
		}
		p.Name = name
		if pace == "" {
			p.Pace = "normal"
		} else {
			p.Pace = pace
		}

		p = *loadParticipantFigures(db, course, &p)
		participants = append(participants, p)
	}
	return participants
}

// loadParticipantFigures fills in the per-student progress figures (runs,
// units, tests, failures, next test, registration, status) on the row. The
// figures are scoped to the whole course — every run of the course the
// student is enrolled in — so the student detail page and the run overview
// always agree.
func loadParticipantFigures(db *sql.DB, course *models.Course, p *RunParticipantRow) *RunParticipantRow {
	var totalUnits, totalTests int
	db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&totalUnits)
	db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id = ?`, course.ID).Scan(&totalTests)

	pc := services.NewProgressCalculator(db, *course)

	p.TotalUnits = totalUnits
	p.TotalTests = totalTests

	// Course runs count: how many runs of this course the participant is
	// enrolled in; reads the same regardless of which run's overview is
	// open. Demo-run enrollments never contribute to a real run's figures.
	db.QueryRow(`
			SELECT COUNT(*) FROM course_run_enrollments cre
			JOIN course_runs cr ON cr.id = cre.course_run_id
			WHERE cre.user_id = ? AND cr.course_id = ?
			  AND COALESCE(cr.status, 'active') <> 'demo'`,
		p.UserID, course.ID).Scan(&p.RunCount)

	db.QueryRow(`
			SELECT COUNT(*) FROM unit_progress up
			JOIN units u ON u.id = up.unit_id
			WHERE up.user_id = ? AND u.course_id = ? AND up.finished_at IS NOT NULL`,
		p.UserID, course.ID).Scan(&p.UnitsDone)

	db.QueryRow(`
			SELECT COUNT(DISTINCT t.id)
			FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			JOIN test_results res ON res.test_registration_id = tr.id
			LEFT JOIN test_dates td ON td.id = tr.test_date_id
			LEFT JOIN course_runs cr ON cr.id = td.course_run_id
			WHERE tr.user_id = ? AND t.course_id = ?
			  AND COALESCE(cr.status, 'active') <> 'demo'`,
		p.UserID, course.ID).Scan(&p.TestsDone)

	// Test failures: every sitting the student attended that was graded as
	// failing — failed twice counts twice, a failure later erased by a pass
	// still counts. Ungraded tests and recorded absences never count.
	db.QueryRow(`
			SELECT COUNT(*)
			FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			JOIN test_results res ON res.test_registration_id = tr.id
			LEFT JOIN test_dates td ON td.id = tr.test_date_id
			LEFT JOIN course_runs cr ON cr.id = td.course_run_id
			WHERE tr.user_id = ? AND t.course_id = ?
			  AND COALESCE(cr.status, 'active') <> 'demo'
			  AND res.attended = 1 AND res.passed = 0`,
		p.UserID, course.ID).Scan(&p.TestsFailed)

	// Next test: the lowest-numbered test with no recorded passing result;
	// 0 when the student has passed every test.
	if err := db.QueryRow(`
			SELECT t.id FROM tests t
			WHERE t.course_id = ?
			  AND NOT EXISTS (
					SELECT 1 FROM test_registrations tr
					JOIN test_results res ON res.test_registration_id = tr.id
					LEFT JOIN test_dates td ON td.id = tr.test_date_id
					LEFT JOIN course_runs cr ON cr.id = td.course_run_id
					WHERE tr.user_id = ? AND tr.test_id = t.id AND res.attended = 1 AND res.passed = 1
					  AND COALESCE(cr.status, 'active') <> 'demo')
			ORDER BY t.running_number ASC LIMIT 1`,
		course.ID, p.UserID).Scan(&p.NextTestID); err != nil {
		p.NextTestID = 0
	}

	// Open failures: failed sittings of the student's next test only.
	if p.NextTestID != 0 {
		db.QueryRow(`
				SELECT COUNT(*)
				FROM test_registrations tr
				JOIN test_results res ON res.test_registration_id = tr.id
				LEFT JOIN test_dates td ON td.id = tr.test_date_id
				LEFT JOIN course_runs cr ON cr.id = td.course_run_id
				WHERE tr.user_id = ? AND tr.test_id = ?
				  AND COALESCE(cr.status, 'active') <> 'demo'
				  AND res.attended = 1 AND res.passed = 0`,
			p.UserID, p.NextTestID).Scan(&p.OpenFailures)
	}

	// Days since last attended: whole days since the most recent test the
	// student actually attended; unset when never attended.
	var lastAttended any
	db.QueryRow(`
			SELECT MAX(td.scheduled_at)
			FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			JOIN test_results res ON res.test_registration_id = tr.id
			JOIN test_dates td ON td.id = tr.test_date_id
			LEFT JOIN course_runs cr ON cr.id = td.course_run_id
			WHERE tr.user_id = ? AND t.course_id = ?
			  AND COALESCE(cr.status, 'active') <> 'demo'
			  AND res.attended = 1`,
		p.UserID, course.ID).Scan(&lastAttended)
	if t, ok := parseAnyDate(lastAttended); ok {
		days := int64(time.Now().Sub(t) / (24 * time.Hour))
		if days < 0 {
			days = 0
		}
		p.DaysSinceLastAttended = sql.NullInt64{Int64: days, Valid: true}
	}

	// Registered ahead: any registration whose test date is still in the
	// future. Registrations for past dates do not count.
	aheadRows, err := db.Query(`
			SELECT td.scheduled_at
			FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			JOIN test_dates td ON td.id = tr.test_date_id
			LEFT JOIN course_runs cr ON cr.id = td.course_run_id
			WHERE tr.user_id = ? AND t.course_id = ?
			  AND COALESCE(cr.status, 'active') <> 'demo'`,
		p.UserID, course.ID)
	if err == nil {
		now := time.Now()
		for aheadRows.Next() {
			var scheduled any
			if err := aheadRows.Scan(&scheduled); err == nil {
				if t, ok := parseAnyDate(scheduled); ok && now.Before(t) {
					p.RegisteredAhead = true
					break
				}
			}
		}
		aheadRows.Close()
	}

	status, _ := pc.ParticipantStatus(p.UserID, p.Pace)
	switch status {
	case services.ParticipantYellow:
		p.Status = "Behind"
		p.StatusClass = "status-yellow"
	case services.ParticipantRed:
		p.Status = "At risk"
		p.StatusClass = "status-red"
	default:
		p.Status = "On track"
		p.StatusClass = "status-green"
	}
	return p
}

// CourseRunOverview is the run's own overview page: exactly the participants
// enrolled in this run, with their progress figures, plus links onward to the
// run's schedule, test dates and enrollments.
func CourseRunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)

		course, cu := requireInstructorOrStaff(w, r, db, slug)
		if course == nil {
			return
		}
		if err != nil {
			http.NotFound(w, r)
			return
		}
		run, err := loadCourseRun(db, course.ID, runID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		participants := loadRunParticipants(db, course, runID)
		if participants == nil {
			participants = []RunParticipantRow{}
		}

		// CSV export
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="run_%d_participants.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Email", "Username", "Name", "Pace", "Units Done", "Total Units",
				"Tests Done", "Total Tests", "Test failures", "Open failures",
				"Days since last attended", "Registered ahead", "Status"})
			for _, p := range participants {
				var open string
				if p.NextTestID != 0 {
					open = strconv.Itoa(p.OpenFailures)
				}
				var days string
				if p.DaysSinceLastAttended.Valid {
					days = strconv.FormatInt(p.DaysSinceLastAttended.Int64, 10)
				}
				cw.Write([]string{
					p.Email, p.Username, p.Name, p.Pace,
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.TestsDone), strconv.Itoa(p.TotalTests),
					strconv.Itoa(p.TestsFailed), open, days,
					boolMark(p.RegisteredAhead), p.Status,
				})
			}
			cw.Flush()
			return
		}

		tmpl.Render(w, "courses/course_run_overview.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      ConsumeFlash(w, r),
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":          run,
				"Instructor":   runInstructorText(db, run),
				"Participants": participants,
				"Summary":      loadNextTestSummary(db, course.ID, participants),
			},
		})
	}
}

func boolMark(b bool) string {
	if b {
		return "yes"
	}
	return ""
}

func parseAnyDate(v any) (time.Time, bool) {
	s, ok := v.(string)
	if !ok {
		if b, isBytes := v.([]byte); isBytes {
			s = string(b)
		}
	}
	if !ok {
		if t, isTime := v.(time.Time); isTime {
			return t, !t.IsZero()
		}
		return time.Time{}, false
	}
	layouts := []string{time.RFC3339,
		"2006-01-02 15:04:05.999999999-07:00",
		"2006-01-02 15:04:05",
		"2006-01-02T15:04:05",
		"2006-01-02"}
	for _, layout := range layouts {
		if t, err := time.Parse(layout, s); err == nil {
			return t, true
		}
	}
	return time.Time{}, false
}

// loadNextTestSummary lists every test of the course in order with the
// run's next-test distribution: how many participants have the test up next,
// and how many of those have at least one failed sitting of it (a second-or-
// later try). Participants who have passed every test contribute to none.
func loadNextTestSummary(db *sql.DB, courseID int64, participants []RunParticipantRow) []NextTestSummaryRow {
	rows, err := db.Query(
		`SELECT id, running_number, title FROM tests WHERE course_id = ? ORDER BY running_number ASC`,
		courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var summary []NextTestSummaryRow
	for rows.Next() {
		var s NextTestSummaryRow
		var id int64
		if err := rows.Scan(&id, &s.RunningNumber, &s.Title); err != nil {
			continue
		}
		for _, p := range participants {
			if p.NextTestID == id {
				s.UpNext++
				if p.OpenFailures >= 1 {
					s.SecondPlus++
				}
			}
		}
		summary = append(summary, s)
	}
	return summary
}

// --- Run enrollments ----------------------------------------------------------

// EnrollCandidate is a course participant not yet enrolled in the run,
// offered in the enrollment select.
type EnrollCandidate struct {
	CourseUserID int64
	Username     string
	Email        string
}

// EnrolledMember is one participant enrolled in the run.
type EnrolledMember struct {
	UserID      int64
	Username    string
	Email       string
	Name        string
	MoveOptions []RunOption
}

// RunOption is one candidate run offered in the "Move to another run" select.
type RunOption struct {
	ID    int64
	Title string
}

// CourseRunEnrollments is the run's enrollments page: the run's roster,
// the enroll-a-participant form, and one Remove from run action per member.
// Course participants without instructor rights (not a staff user either)
// may still open the page: they see the roster but none of the controls,
// and are told why.
func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, err := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu, loadErr := LoadCourseAndCourseUser(db, slug, user.ID)
		if loadErr != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if cu == nil && !user.IsStaff {
			http.Error(w, "forbidden", http.StatusForbidden)
			return
		}
		if err != nil {
			http.NotFound(w, r)
			return
		}
		run, err := loadCourseRun(db, course.ID, runID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		canManage := canManageRun(user, cu)
		members := loadRunEnrolledMembers(db, course.ID, runID)
		var candidates []EnrollCandidate
		if canManage {
			candidates = loadRunEnrollCandidates(db, course.ID, runID)
		}

		tmpl.Render(w, "courses/course_run_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":        run,
				"Members":    members,
				"Candidates": candidates,
				"CanManage":  canManage,
			},
		})
	}
}

// loadRunEnrolledMembers lists everyone enrolled in the run, together with
// the runs they could be moved to: all other runs of the course the
// participant is not already enrolled in. It never offers the run they are
// being moved from, nor a run they already hold — no one is ever enrolled in
// the same run twice.
func loadRunEnrolledMembers(db *sql.DB, courseID, runID int64) []EnrolledMember {
	rows, err := db.Query(`
		SELECT u.id, u.username, u.email, u.first_name, u.last_name
		FROM course_run_enrollments cre
		JOIN users u ON u.id = cre.user_id
		WHERE cre.course_run_id = ?
		ORDER BY u.last_name, u.first_name, u.username`, runID)
	if err != nil {
		return []EnrolledMember{}
	}
	defer rows.Close()

	members := []EnrolledMember{}
	for rows.Next() {
		var m EnrolledMember
		var firstName, lastName sql.NullString
		if err := rows.Scan(&m.UserID, &m.Username, &m.Email, &firstName, &lastName); err != nil {
			continue
		}
		m.Name = strings.TrimSpace(firstName.String + " " + lastName.String)
		if m.Name == "" {
			m.Name = m.Username
		}
		m.MoveOptions = loadRunMoveOptions(db, courseID, m.UserID)
		members = append(members, m)
	}
	return members
}

// loadRunMoveOptions lists the runs of the course a participant is not yet
// enrolled in, in the same order the run list uses.
func loadRunMoveOptions(db *sql.DB, courseID, userID int64) []RunOption {
	rows, err := db.Query(`
		SELECT cr.id, cr.title
		FROM course_runs cr
		WHERE cr.course_id = ?
		  AND NOT EXISTS (
				SELECT 1 FROM course_run_enrollments cre
				WHERE cre.user_id = ? AND cre.course_run_id = cr.id)
		ORDER BY (cr.semester IS NULL) ASC, cr.semester DESC,
		         COALESCE(cr.study_program, '') ASC, COALESCE(cr.course_level, '') ASC, cr.id ASC`,
		courseID, userID)
	if err != nil {
		return []RunOption{}
	}
	defer rows.Close()

	options := []RunOption{}
	for rows.Next() {
		var o RunOption
		if err := rows.Scan(&o.ID, &o.Title); err != nil {
			continue
		}
		options = append(options, o)
	}
	return options
}

// loadRunEnrollCandidates lists the course's participants not already in this run.
func loadRunEnrollCandidates(db *sql.DB, courseID, runID int64) []EnrollCandidate {
	rows, err := db.Query(`
		SELECT cu2.id, u.username, u.email
		FROM course_users cu2
		JOIN users u ON u.id = cu2.user_id
		WHERE cu2.course_id = ? AND cu2.is_participant = 1
		  AND NOT EXISTS (
				SELECT 1 FROM course_run_enrollments cre
				WHERE cre.user_id = cu2.user_id AND cre.course_run_id = ?)
		ORDER BY u.username, u.email`, courseID, runID)
	if err != nil {
		return []EnrollCandidate{}
	}
	defer rows.Close()

	candidates := []EnrollCandidate{}
	for rows.Next() {
		var c EnrollCandidate
		if err := rows.Scan(&c.CourseUserID, &c.Username, &c.Email); err != nil {
			continue
		}
		candidates = append(candidates, c)
	}
	return candidates
}

// CourseRunEnrollPost enrolls the selected course participant in this run.
func CourseRunEnrollPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		backURL := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/enrollments"

		user := MustGetUser(r)
		course, cu, loadErr := LoadCourseAndCourseUser(db, slug, user.ID)
		if loadErr != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if !canManageRun(user, cu) {
			SetFlash(w, FlashMessage{Type: "error", Message: onlyInstructorsMessage})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}
		if _, err := loadRunTitle(db, course.ID, runID); err != nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		courseUserID := parseInt64(r.FormValue("course_user_id"))
		var userID int64
		if err := db.QueryRow(`
			SELECT user_id FROM course_users WHERE id = ? AND course_id = ?`,
			courseUserID, course.ID).Scan(&userID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, backURL, http.StatusFound)
			return
		}

		var username, runTitle string
		if err := db.QueryRow(`SELECT username FROM users WHERE id = ?`, userID).Scan(&username); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, backURL, http.StatusFound)
			return
		}
		db.QueryRow(`SELECT title FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(&runTitle)

		var seq int
		db.QueryRow(`SELECT COALESCE(MAX(sequence), 0) + 1 FROM course_run_enrollments WHERE course_run_id = ?`, runID).Scan(&seq)

		_, err := db.Exec(`
			INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id, sequence)
			VALUES (?, ?, ?)`, userID, runID, seq)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll participant."})
			http.Redirect(w, r, backURL, http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, runTitle)})
		http.Redirect(w, r, backURL, http.StatusFound)
	}
}

// CourseRunUnenrollPost removes a participant from this run.
func CourseRunUnenrollPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		uidStr := r.PathValue("uid")
		uid, _ := strconv.ParseInt(uidStr, 10, 64)
		backURL := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/enrollments"

		user := MustGetUser(r)
		course, cu, loadErr := LoadCourseAndCourseUser(db, slug, user.ID)
		if loadErr != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if !canManageRun(user, cu) {
			SetFlash(w, FlashMessage{Type: "error", Message: onlyInstructorsMessage})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}
		runTitle, err := loadRunTitle(db, course.ID, runID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		var username string
		if err := db.QueryRow(`SELECT username FROM users WHERE id = ?`, uid).Scan(&username); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, backURL, http.StatusFound)
			return
		}

		if _, err := db.Exec(`
			DELETE FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`,
			runID, uid); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not remove participant."})
			http.Redirect(w, r, backURL, http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, runTitle)})
		http.Redirect(w, r, backURL, http.StatusFound)
	}
}

// CourseRunMovePost moves a participant from this run to another run of the
// same course: the enrollment in this run is removed and the enrollment in
// the target run added. Test results and registrations are untouched — they
// are aggregated by test number across every run the participant is enrolled
// in, so progress survives the move unchanged.
func CourseRunMovePost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		uidStr := r.PathValue("uid")
		uid, _ := strconv.ParseInt(uidStr, 10, 64)
		backURL := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/enrollments"

		user := MustGetUser(r)
		course, cu, loadErr := LoadCourseAndCourseUser(db, slug, user.ID)
		if loadErr != nil || course == nil {
			http.NotFound(w, r)
			return
		}
		if !canManageRun(user, cu) {
			SetFlash(w, FlashMessage{Type: "error", Message: onlyInstructorsMessage})
			http.Redirect(w, r, backURL, http.StatusSeeOther)
			return
		}
		if _, err := loadRunTitle(db, course.ID, runID); err != nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		targetID := parseInt64(r.FormValue("target_run_id"))
		var targetCourseID int64
		err := db.QueryRow(`SELECT course_id FROM course_runs WHERE id = ?`, targetID).Scan(&targetCourseID)
		if err != nil || targetCourseID != course.ID {
			SetFlash(w, FlashMessage{Type: "error", Message: "Target run not found."})
			http.Redirect(w, r, backURL, http.StatusFound)
			return
		}

		var username, targetTitle string
		if err := db.QueryRow(`SELECT username FROM users WHERE id = ?`, uid).Scan(&username); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, backURL, http.StatusFound)
			return
		}
		db.QueryRow(`SELECT title FROM course_runs WHERE id = ?`, targetID).Scan(&targetTitle)

		var enrolled int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			uid, runID).Scan(&enrolled)
		if enrolled == 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant is not enrolled in this run."})
			http.Redirect(w, r, backURL, http.StatusFound)
			return
		}

		tx, err := db.Begin()
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		if _, err = tx.Exec(`
			DELETE FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			uid, runID); err != nil {
			tx.Rollback()
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not move participant."})
			http.Redirect(w, r, backURL, http.StatusFound)
			return
		}
		var seq int
		tx.QueryRow(`SELECT COALESCE(MAX(sequence), 0) + 1 FROM course_run_enrollments WHERE course_run_id = ?`,
			targetID).Scan(&seq)
		if _, err = tx.Exec(`
			INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id, sequence)
			VALUES (?, ?, ?)`, uid, targetID, seq); err != nil {
			tx.Rollback()
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not move participant."})
			http.Redirect(w, r, backURL, http.StatusFound)
			return
		}
		if err = tx.Commit(); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not move participant."})
			http.Redirect(w, r, backURL, http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s to %s.", username, targetTitle)})
		http.Redirect(w, r, backURL, http.StatusFound)
	}
}
