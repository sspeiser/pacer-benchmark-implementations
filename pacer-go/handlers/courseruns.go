package handlers

import (
	"database/sql"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"

	"pacer/models"
	"pacer/services"
)

// semesterPattern is the required semester format: a four-digit year, a
// hyphen, then uppercase SS (summer) or WS (winter), e.g. "2026-WS".
var semesterPattern = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

// semesterFormatMessage is the exact message shown when a non-Demo run is
// given a semester that does not match the required format.
const semesterFormatMessage = "Semester must look like 2026-WS or 2026-SS."

var validRunStatuses = map[string]bool{
	"active":    true,
	"completed": true,
	"demo":      true,
}

// ParticipantStatusLabel renders the overall RAG status as the exact badge
// text mandated for the run overview: On track, Behind or At risk.
func ParticipantStatusLabel(status string) string {
	switch status {
	case "YELLOW":
		return "Behind"
	case "RED":
		return "At risk"
	default:
		return "On track"
	}
}

// runParticipantRow is one row of a course-run overview's participant table.
// Every metric is computed over the participant's whole history in the
// course — every run they are or were enrolled in — matching the CourseRuns
// figure.
type runParticipantRow struct {
	User                  models.User
	Pace                  string
	UnitsDone             int
	TotalUnits            int
	TestsDone             int
	TotalTests            int
	TestFailures          int    // failed sittings across the whole history
	OpenFailures          string // failed sittings of the next test, or "—" when every test is passed
	DaysSinceLastAttended string // whole days since the last attended test, or "—" when never attended
	RegisteredAhead       bool   // any registration for a future test date
	CourseRuns            int
	Status                string
}

// nextTestSummaryRow is one row of the run overview's next-test summary: how
// many of the run's participants have the test up next and how many of those
// are on a second-or-later try.
type nextTestSummaryRow struct {
	Test      models.Test
	UpNext    int
	SecondTry int
}

// CourseRunOverview shows exactly the participants enrolled in one course
// run, with the same per-participant progress figures the course-wide
// overview showed, plus links to the run's schedule, test dates and
// enrollments pages.
func CourseRunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadRunForCourse(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// The roster is the run's own enrollments, not the course's
		// participants. A user enrolled in a different run does not appear.
		// Staff-role users never appear on any overview, and a Demo run
		// presents no progression roster at all: every enrollment made in a
		// Demo run is excluded from progression figures.
		var participants []runParticipantRow
		var summary []nextTestSummaryRow
		if run.Status != "demo" {
			participants, summary, err = overviewParticipants(db, course.ID, runID)
			if err != nil {
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
		}

		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="run_%d_participants.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Name", "Email", "Pace", "Units Done", "Total Units", "Tests Done", "Total Tests", "Test Failures", "Open Failures", "Days Since Last Attended", "Registered Ahead", "Course Runs", "Status"})
			for _, p := range participants {
				registeredAhead := ""
				if p.RegisteredAhead {
					registeredAhead = "✓"
				}
				cw.Write([]string{
					strings.TrimSpace(p.User.FirstName + " " + p.User.LastName),
					p.User.Email, p.Pace,
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.TestsDone), strconv.Itoa(p.TotalTests),
					strconv.Itoa(p.TestFailures), p.OpenFailures, p.DaysSinceLastAttended,
					registeredAhead, strconv.Itoa(p.CourseRuns),
					ParticipantStatusLabel(p.Status),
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
			Data: map[string]any{
				"Run":          run,
				"Participants": participants,
				"TestSummary":  summary,
			},
		})
	}
}

// overviewParticipants loads the progression roster of one course run: the
// run's own enrollments, excluding staff-role users, with per-participant
// progress figures and a cross-run enrollment count, plus the run's
// next-test summary.
func overviewParticipants(db *sql.DB, courseID, runID int64) ([]runParticipantRow, []nextTestSummaryRow, error) {
	rows, err := db.Query(`
		SELECT u.id, u.email, u.first_name, u.last_name, u.username,
		       COALESCE(cu.pace, 'normal'), cre.enrolled_at
		FROM course_run_enrollments cre
		JOIN users u ON u.id = cre.user_id
		LEFT JOIN course_users cu ON cu.user_id = cre.user_id AND cu.course_id = ?
		WHERE cre.course_run_id = ? AND u.is_staff = 0
		ORDER BY u.username ASC`, courseID, runID)
	if err != nil {
		return nil, nil, err
	}
	defer rows.Close()

	course, err := loadCourseByID(db, courseID)
	if err != nil {
		return nil, nil, err
	}
	pc := services.NewProgressCalculator(db, *course)
	upNext := make(map[int64]int)
	secondTry := make(map[int64]int)
	var participants []runParticipantRow
	for rows.Next() {
		var p runParticipantRow
		var enrolledAt time.Time
		if err := rows.Scan(&p.User.ID, &p.User.Email, &p.User.FirstName, &p.User.LastName,
			&p.User.Username, &p.Pace, &enrolledAt); err != nil {
			continue
		}

		units, err := pc.ComputeUnitsWithStatus(p.User.ID, p.Pace)
		if err != nil {
			continue
		}
		tests, err := pc.ComputeTestsWithStatus(p.User.ID, p.Pace)
		if err != nil {
			continue
		}

		p.TotalUnits = len(units)
		p.TotalTests = len(tests)
		for _, u := range units {
			if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
				p.UnitsDone++
			}
		}
		for _, t := range tests {
			if t.Status == services.StatusPassedOnTime || t.Status == services.StatusPassedLate {
				p.TestsDone++
			}
		}
		p.Status, _ = pc.ParticipantStatus(p.User.ID, p.Pace)

		// Total failed sittings: every result across the participant's whole
		// history in the course where they attended and were graded as
		// failing. Failing the same test twice counts twice; a test that was
		// failed and later passed keeps its failures. A test that was not
		// attended, or a result awaiting a grade, never counts.
		db.QueryRow(`
			SELECT COUNT(*)
			FROM test_results res
			JOIN test_registrations tr ON tr.id = res.test_registration_id
			JOIN tests t ON t.id = tr.test_id
			WHERE tr.user_id = ? AND t.course_id = ? AND res.attended = 1 AND res.passed = 0`,
			p.User.ID, courseID).Scan(&p.TestFailures)

		// Next test: the lowest-numbered test with no recorded passing
		// result. Open failures counts failed sittings of exactly that test;
		// a participant who has passed every test has no next test and shows
		// a non-numeric placeholder instead.
		nextTestID, err := pc.NextNotYetPassedTestID(p.User.ID)
		if err != nil {
			nextTestID = 0
		}
		p.OpenFailures = "—"
		openFailures := 0
		if nextTestID != 0 {
			db.QueryRow(`
				SELECT COUNT(*)
				FROM test_results res
				JOIN test_registrations tr ON tr.id = res.test_registration_id
				WHERE tr.user_id = ? AND tr.test_id = ? AND res.attended = 1 AND res.passed = 0`,
				p.User.ID, nextTestID).Scan(&openFailures)
			p.OpenFailures = strconv.Itoa(openFailures)
		}

		// Days since the most recent attended test, counted as whole days.
		// A no-show or an ungraded result never counts as attended. The driver
		// returns the MAX() aggregate as text, so parse it explicitly.
		var lastAttendedStr sql.NullString
		db.QueryRow(`
			SELECT MAX(td.scheduled_at)
			FROM test_results res
			JOIN test_registrations tr ON tr.id = res.test_registration_id
			JOIN tests t ON t.id = tr.test_id
			JOIN test_dates td ON td.id = tr.test_date_id
			WHERE tr.user_id = ? AND t.course_id = ? AND res.attended = 1`,
			p.User.ID, courseID).Scan(&lastAttendedStr)
		p.DaysSinceLastAttended = "—"
		if lastAttendedStr.Valid && lastAttendedStr.String != "" {
			if lastAttended, err := parseDBTime(lastAttendedStr.String); err == nil {
				p.DaysSinceLastAttended = strconv.Itoa(int(time.Since(lastAttended).Hours() / 24))
			}
		}

		// Registered ahead: at least one registration for a test date still
		// in the future. A registration for a date already past does not
		// count.
		var ahead int
		db.QueryRow(`
			SELECT COUNT(*)
			FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			JOIN test_dates td ON td.id = tr.test_date_id
			WHERE tr.user_id = ? AND t.course_id = ? AND td.scheduled_at > ?`,
			p.User.ID, courseID, time.Now()).Scan(&ahead)
		p.RegisteredAhead = ahead > 0

		// Course runs: the number of (non-Demo) runs of this course the
		// participant is enrolled in. Demo-run enrollments are excluded so
		// the count reads the same from every run's overview and a Demo
		// enrollment cannot leak into a real run's figures.
		db.QueryRow(`
			SELECT COUNT(*) FROM course_run_enrollments cre
			JOIN course_runs cr ON cr.id = cre.course_run_id
			WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'demo'`,
			p.User.ID, courseID).Scan(&p.CourseRuns)

		// Feed the next-test summary: each participant contributes to the
		// "up next" of exactly one test (their next one), or of none when
		// every test is passed; "second-or-later try" counts those of them
		// who have at least one failed sitting of that test.
		if nextTestID != 0 {
			upNext[nextTestID]++
			if openFailures > 0 {
				secondTry[nextTestID]++
			}
		}

		participants = append(participants, p)
	}
	if err := rows.Err(); err != nil {
		return nil, nil, err
	}

	// The summary lists every test of the course in order, including those
	// with an up-next count of zero.
	testRows, err := db.Query(`
		SELECT id, course_id, running_number, title, description, after_unit_id
		FROM tests WHERE course_id = ? ORDER BY running_number ASC`, courseID)
	if err != nil {
		return participants, nil, err
	}
	defer testRows.Close()

	var summary []nextTestSummaryRow
	for testRows.Next() {
		var row nextTestSummaryRow
		if err := testRows.Scan(&row.Test.ID, &row.Test.CourseID, &row.Test.RunningNumber,
			&row.Test.Title, &row.Test.Description, &row.Test.AfterUnitID); err != nil {
			continue
		}
		row.UpNext = upNext[row.Test.ID]
		row.SecondTry = secondTry[row.Test.ID]
		summary = append(summary, row)
	}
	return participants, summary, nil
}

// loadCourseByID loads a course by id.
func loadCourseByID(db *sql.DB, courseID int64) (*models.Course, error) {
	var c models.Course
	err := db.QueryRow(`
		SELECT id, title, description, slug, sprint_course_runs, normal_course_runs, marathon_course_runs,
		       created_at, updated_at
		FROM courses WHERE id = ?`, courseID).Scan(
		&c.ID, &c.Title, &c.Description, &c.Slug,
		&c.SprintCourseRuns, &c.NormalCourseRuns, &c.MarathonCourseRuns,
		&c.CreatedAt, &c.UpdatedAt,
	)
	if err != nil {
		return nil, err
	}
	return &c, nil
}

// CourseRunEnrollments shows the run's own roster and offers enrolling course
// participants who are not yet in the run and removing those who are.
func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu, canManage, ok := loadRunManagePage(w, r, db, slug)
		if !ok {
			return
		}

		run, err := loadRunForCourse(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		type EnrolledRow struct {
			User           models.User
			EnrollmentID   int64
			MoveCandidates []models.CourseRun
		}
		eRows, err := db.Query(`
			SELECT cre.id, u.id, u.email, u.username, u.first_name, u.last_name
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.course_run_id = ?
			ORDER BY u.username ASC`, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var enrolled []EnrolledRow
		for eRows.Next() {
			var row EnrolledRow
			if eRows.Scan(&row.EnrollmentID, &row.User.ID, &row.User.Email, &row.User.Username,
				&row.User.FirstName, &row.User.LastName) == nil {
				// Move destinations: the course's other runs this participant
				// is not already enrolled in — never the run they are being
				// moved from, never a run they already hold.
				mRows, mErr := db.Query(`
					SELECT cr.id, cr.course_id, cr.title, cr.start_date, cr.end_date,
					       cr.weeks, cr.excluded_weeks, cr.test_date_count, cr.enrollment_open
					FROM course_runs cr
					WHERE cr.course_id = ?
					  AND cr.id NOT IN (SELECT course_run_id FROM course_run_enrollments WHERE user_id = ?)
					ORDER BY cr.start_date ASC, cr.id ASC`, course.ID, row.User.ID)
				if mErr == nil && mRows != nil {
					for mRows.Next() {
						var cand models.CourseRun
						var excludedJSON string
						if mRows.Scan(&cand.ID, &cand.CourseID, &cand.Title, &cand.StartDate, &cand.EndDate,
							&cand.Weeks, &excludedJSON, &cand.TestDateCount, &cand.EnrollmentOpen) == nil {
							_ = json.Unmarshal([]byte(excludedJSON), &cand.ExcludedWeeks)
							row.MoveCandidates = append(row.MoveCandidates, cand)
						}
					}
					mRows.Close()
				}
				enrolled = append(enrolled, row)
			}
		}
		eRows.Close()

		type CandidateRow struct {
			CourseUserID int64
			User         models.User
		}
		cRows, err := db.Query(`
			SELECT cu.id, u.id, u.email, u.username
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.is_participant = 1
			  AND cu.user_id NOT IN (SELECT user_id FROM course_run_enrollments WHERE course_run_id = ?)
			ORDER BY u.username ASC`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var candidates []CandidateRow
		for cRows.Next() {
			var row CandidateRow
			if cRows.Scan(&row.CourseUserID, &row.User.ID, &row.User.Email, &row.User.Username) == nil {
				candidates = append(candidates, row)
			}
		}
		cRows.Close()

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
				"CanManage":  canManage,
			},
		})
	}
}

// CourseRunEnrollPost enrolls a course participant who is not yet in the run.
func CourseRunEnrollPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, _ := requireEnrollmentManager(w, r, db, slug, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments/")
		if course == nil {
			return
		}

		run, err := loadRunForCourse(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		courseUserID, _ := strconv.ParseInt(r.FormValue("course_user_id"), 10, 64)

		var userID int64
		var username string
		err = db.QueryRow(`
			SELECT cu.user_id, u.username
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.id = ? AND cu.course_id = ? AND cu.is_participant = 1`,
			courseUserID, course.ID).Scan(&userID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments/", http.StatusFound)
			return
		}

		var exists int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`,
			runID, userID).Scan(&exists)
		if exists > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant is already enrolled in this run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments/", http.StatusFound)
			return
		}

		var seq int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id IN (SELECT id FROM course_runs WHERE course_id = ?)`,
			userID, course.ID).Scan(&seq)

		_, err = db.Exec(`INSERT INTO course_run_enrollments (user_id, course_run_id, sequence) VALUES (?, ?, ?)`,
			userID, runID, seq+1)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll participant."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments/", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, run.Title)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments/", http.StatusFound)
	}
}

// CourseRunUnenrollPost removes a participant from the run.
func CourseRunUnenrollPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		enrollmentIDStr := r.PathValue("enrollmentID")
		enrollmentID, _ := strconv.ParseInt(enrollmentIDStr, 10, 64)

		course, _ := requireEnrollmentManager(w, r, db, slug, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments/")
		if course == nil {
			return
		}

		run, err := loadRunForCourse(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		var username string
		err = db.QueryRow(`
			SELECT u.username
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.id = ? AND cre.course_run_id = ?`, enrollmentID, runID).Scan(&username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Enrollment not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments/", http.StatusFound)
			return
		}

		_, err = db.Exec(`DELETE FROM course_run_enrollments WHERE id = ?`, enrollmentID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not remove participant."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments/", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, run.Title)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments/", http.StatusFound)
	}
}

// CourseRunMovePost moves a participant from this run to another run of the
// course. The enrollment record is re-pointed to the target run; test
// registrations and results are untouched, so the participant's progress —
// per-test badges and aggregate counts, both aggregated by test number across
// every run — reads the same before and after the move.
func CourseRunMovePost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		enrollmentIDStr := r.PathValue("enrollmentID")
		enrollmentID, _ := strconv.ParseInt(enrollmentIDStr, 10, 64)

		course, _ := requireEnrollmentManager(w, r, db, slug, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments/")
		if course == nil {
			return
		}

		if _, err := loadRunForCourse(db, runID, course.ID); err != nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		targetRunID, _ := strconv.ParseInt(r.FormValue("target_run_id"), 10, 64)

		var userID int64
		var username string
		err := db.QueryRow(`
			SELECT cre.user_id, u.username
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.id = ? AND cre.course_run_id = ?`, enrollmentID, runID).Scan(&userID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Enrollment not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments/", http.StatusFound)
			return
		}

		// The target must be a run of this course.
		var targetTitle string
		err = db.QueryRow(`SELECT title FROM course_runs WHERE id = ? AND course_id = ?`,
			targetRunID, course.ID).Scan(&targetTitle)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Target run not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments/", http.StatusFound)
			return
		}

		// Never move into a run the participant already holds.
		var exists int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`,
			targetRunID, userID).Scan(&exists)
		if exists > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant is already enrolled in the target run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments/", http.StatusFound)
			return
		}

		_, err = db.Exec(`UPDATE course_run_enrollments SET course_run_id = ? WHERE id = ?`,
			targetRunID, enrollmentID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not move participant."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments/", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s to %s.", username, targetTitle)})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/enrollments/", http.StatusFound)
	}
}

// loadRunForCourse loads a course run by id, verifying it belongs to the
// given course, and joins its assigned instructor.
func loadRunForCourse(db *sql.DB, runID int64, courseID int64) (*models.CourseRun, error) {
	var run models.CourseRun
	var excludedJSON string
	var semester, studyProgram, courseLevel sql.NullString
	var instructorID sql.NullInt64
	var username sql.NullString
	err := db.QueryRow(`
		SELECT cr.id, cr.course_id, cr.title, cr.semester, cr.study_program, cr.course_level,
		       cr.instructor_id, u.username, cr.status, cr.start_date, cr.end_date, cr.weeks,
		       cr.excluded_weeks, cr.test_date_count, cr.enrollment_open
		FROM course_runs cr
		LEFT JOIN users u ON u.id = cr.instructor_id
		WHERE cr.id = ? AND cr.course_id = ?`, runID, courseID).Scan(
		&run.ID, &run.CourseID, &run.Title, &semester, &studyProgram, &courseLevel,
		&instructorID, &username, &run.Status, &run.StartDate, &run.EndDate, &run.Weeks,
		&excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
	)
	if err != nil {
		return nil, err
	}
	run.Semester = semester.String
	run.StudyProgram = studyProgram.String
	run.CourseLevel = courseLevel.String
	if instructorID.Valid {
		id := instructorID.Int64
		run.InstructorID = &id
		if username.Valid {
			run.Instructor = &models.User{ID: id, Username: username.String}
		}
	}
	_ = json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
	return &run, nil
}

// loadActiveRuns returns the course's Active runs that the given user is the
// assigned instructor of, ordered by start date. It feeds the direct menu
// entries in the instructor sidebar.
func loadActiveRuns(db *sql.DB, courseID, userID int64) []models.CourseRun {
	rows, err := db.Query(`
		SELECT cr.id, cr.course_id, cr.title, cr.semester, cr.study_program, cr.course_level,
		       cr.instructor_id, u.username, cr.status, cr.start_date, cr.end_date, cr.weeks,
		       cr.excluded_weeks, cr.test_date_count, cr.enrollment_open
		FROM course_runs cr
		LEFT JOIN users u ON u.id = cr.instructor_id
		WHERE cr.course_id = ? AND cr.instructor_id = ? AND cr.status = 'active'
		ORDER BY cr.start_date ASC, cr.id ASC`, courseID, userID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var runs []models.CourseRun
	for rows.Next() {
		var run models.CourseRun
		var excludedJSON string
		var semester, studyProgram, courseLevel sql.NullString
		var instructorID sql.NullInt64
		var username sql.NullString
		if err := rows.Scan(
			&run.ID, &run.CourseID, &run.Title, &semester, &studyProgram, &courseLevel,
			&instructorID, &username, &run.Status, &run.StartDate, &run.EndDate, &run.Weeks,
			&excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
		); err != nil {
			continue
		}
		run.Semester = semester.String
		run.StudyProgram = studyProgram.String
		run.CourseLevel = courseLevel.String
		if instructorID.Valid {
			id := instructorID.Int64
			run.InstructorID = &id
			if username.Valid {
				run.Instructor = &models.User{ID: id, Username: username.String}
			}
		}
		_ = json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
		runs = append(runs, run)
	}
	return runs
}

// loadInstructorCandidates returns every staff user of the application
// together with every instructor of the course. The run's currently assigned
// instructor, if any, is always among the options even if neither staff nor a
// course instructor.
func loadInstructorCandidates(db *sql.DB, courseID int64, currentInstructorID *int64) ([]models.User, error) {
	rows, err := db.Query(`
		SELECT DISTINCT u.id, u.username, u.email, u.first_name, u.last_name
		FROM users u
		WHERE u.is_staff = 1 OR u.id IN (
			SELECT user_id FROM course_users WHERE course_id = ? AND is_instructor = 1
		)
		ORDER BY u.username ASC`, courseID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var users []models.User
	seen := make(map[int64]bool)
	for rows.Next() {
		var u models.User
		if err := rows.Scan(&u.ID, &u.Username, &u.Email, &u.FirstName, &u.LastName); err != nil {
			continue
		}
		seen[u.ID] = true
		users = append(users, u)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}

	if currentInstructorID != nil && !seen[*currentInstructorID] {
		var u models.User
		err := db.QueryRow(`SELECT id, username, email, first_name, last_name FROM users WHERE id = ?`, *currentInstructorID).
			Scan(&u.ID, &u.Username, &u.Email, &u.FirstName, &u.LastName)
		if err == nil {
			users = append(users, u)
		}
	}
	return users, nil
}

// parseRunForm reads the create/edit form into a CourseRun. It returns a
// non-empty message when the submitted data is rejected; the run is then not
// persisted.
func parseRunForm(r *http.Request) (models.CourseRun, string) {
	if err := r.ParseForm(); err != nil {
		return models.CourseRun{}, "Bad request."
	}

	var run models.CourseRun
	run.Title = strings.TrimSpace(r.FormValue("title"))
	run.Semester = strings.TrimSpace(r.FormValue("semester"))
	run.StudyProgram = strings.TrimSpace(r.FormValue("study_program"))
	run.CourseLevel = strings.TrimSpace(r.FormValue("course_level"))
	run.StartDate = strings.TrimSpace(r.FormValue("start_date"))
	run.EndDate = strings.TrimSpace(r.FormValue("end_date"))

	status := strings.ToLower(strings.TrimSpace(r.FormValue("status")))
	if !validRunStatuses[status] {
		status = "active"
	}
	run.Status = status

	// Semester format rule: enforced for every status except Demo. A run may
	// be missing its semester (surfaced as Needs review); a provided semester
	// must match the required format unless the run is a Demo run.
	if status != "demo" && run.Semester != "" && !semesterPattern.MatchString(run.Semester) {
		return run, semesterFormatMessage
	}

	if run.StartDate == "" || run.EndDate == "" {
		return run, "Start date and end date are required."
	}

	run.Weeks, _ = strconv.Atoi(strings.TrimSpace(r.FormValue("weeks")))
	if run.Weeks < 1 {
		run.Weeks = 12
	}
	run.TestDateCount, _ = strconv.Atoi(strings.TrimSpace(r.FormValue("test_date_count")))
	if run.TestDateCount < 1 {
		run.TestDateCount = 6
	}
	for _, w := range splitComma(r.FormValue("excluded_weeks")) {
		if n, err := strconv.Atoi(w); err == nil && n > 0 {
			run.ExcludedWeeks = append(run.ExcludedWeeks, n)
		}
	}
	if ins := strings.TrimSpace(r.FormValue("instructor")); ins != "" {
		if id, err := strconv.ParseInt(ins, 10, 64); err == nil {
			run.InstructorID = &id
		}
	}
	return run, ""
}

// nullStr converts an empty string to a NULL database value.
func nullStr(s string) any {
	if s == "" {
		return nil
	}
	return s
}

// parseDBTime parses a timestamp value read back from SQLite. Direct column
// scans into time.Time are handled by the driver, but values produced by
// aggregate functions (e.g. MAX) come back as text; this accepts the layouts
// the driver writes and the common SQLite text formats.
func parseDBTime(s string) (time.Time, error) {
	for _, layout := range []string{
		time.RFC3339Nano,
		time.RFC3339,
		"2006-01-02 15:04:05.999999999-07:00",
		"2006-01-02 15:04:05.999999999",
		"2006-01-02 15:04:05",
	} {
		if t, err := time.Parse(layout, s); err == nil {
			return t, nil
		}
	}
	return time.Time{}, fmt.Errorf("unparseable db time %q", s)
}

// CourseRunCreateForm shows the create course run form.
func CourseRunCreateForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu, canManage, ok := loadRunManagePage(w, r, db, slug)
		if !ok {
			return
		}

		var instructors []models.User
		if canManage {
			var err error
			instructors, err = loadInstructorCandidates(db, course.ID, nil)
			if err != nil {
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
		}

		run := models.CourseRun{Status: "active", Weeks: 12, TestDateCount: 6, EnrollmentOpen: true}
		tmpl.Render(w, "courses/course_run_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":         run,
				"Instructors": instructors,
				"IsEdit":      false,
				"CanManage":   canManage,
				"FormAction":  "/courses/" + slug + "/instructor/courseruns/new",
			},
		})
	}
}

// CourseRunCreatePost creates a course run from the create form.
func CourseRunCreatePost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")

		course, _ := requireEnrollmentManager(w, r, db, slug, "/courses/"+slug+"/instructor/courseruns/new")
		if course == nil {
			return
		}

		run, errMsg := parseRunForm(r)
		if errMsg != "" {
			SetFlash(w, FlashMessage{Type: "error", Message: errMsg})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new", http.StatusFound)
			return
		}

		excludedJSON, _ := json.Marshal(run.ExcludedWeeks)
		_, err := db.Exec(`
			INSERT INTO course_runs (course_id, title, semester, study_program, course_level,
			                         instructor_id, status, start_date, end_date, weeks,
			                         excluded_weeks, test_date_count, enrollment_open)
			VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)`,
			course.ID, run.Title, nullStr(run.Semester), nullStr(run.StudyProgram), nullStr(run.CourseLevel),
			run.InstructorID, run.Status, run.StartDate, run.EndDate, run.Weeks,
			string(excludedJSON), run.TestDateCount)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not create course run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/new", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
	}
}

// CourseRunEditForm shows the edit course run form.
func CourseRunEditForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu, canManage, ok := loadRunManagePage(w, r, db, slug)
		if !ok {
			return
		}

		run, err := loadRunForCourse(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		var instructors []models.User
		if canManage {
			var err error
			instructors, err = loadInstructorCandidates(db, course.ID, run.InstructorID)
			if err != nil {
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
		}

		tmpl.Render(w, "courses/course_run_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":         run,
				"Instructors": instructors,
				"IsEdit":      true,
				"CanManage":   canManage,
				"FormAction":  "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/edit/",
			},
		})
	}
}

// CourseRunEditPost updates a course run from the edit form.
func CourseRunEditPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, _ := requireEnrollmentManager(w, r, db, slug, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit/")
		if course == nil {
			return
		}

		run, errMsg := parseRunForm(r)
		if errMsg != "" {
			SetFlash(w, FlashMessage{Type: "error", Message: errMsg})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit/", http.StatusFound)
			return
		}

		var exists int
		err := db.QueryRow(`SELECT COUNT(*) FROM course_runs WHERE id = ? AND course_id = ?`, runID, course.ID).Scan(&exists)
		if err != nil || exists == 0 {
			http.NotFound(w, r)
			return
		}

		excludedJSON, _ := json.Marshal(run.ExcludedWeeks)
		_, err = db.Exec(`
			UPDATE course_runs SET title = ?, semester = ?, study_program = ?, course_level = ?,
			       instructor_id = ?, status = ?, start_date = ?, end_date = ?, weeks = ?,
			       excluded_weeks = ?, test_date_count = ?
			WHERE id = ? AND course_id = ?`,
			run.Title, nullStr(run.Semester), nullStr(run.StudyProgram), nullStr(run.CourseLevel),
			run.InstructorID, run.Status, run.StartDate, run.EndDate, run.Weeks,
			string(excludedJSON), run.TestDateCount, runID, course.ID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not update course run."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+runIDStr+"/edit/", http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns", http.StatusFound)
	}
}

// CourseRunTestDates shows a run's test dates and offers recording results,
// exporting registrations and generating new test dates.
func CourseRunTestDates(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadRunForCourse(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		type TestDateItem struct {
			TestDate          models.TestDate
			RegistrationCount int
		}
		tdRows, _ := db.Query(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, runID)
		var testDates []TestDateItem
		if tdRows != nil {
			for tdRows.Next() {
				var item TestDateItem
				tdRows.Scan(&item.TestDate.ID, &item.TestDate.CourseRunID, &item.TestDate.ScheduledAt, &item.TestDate.RegistrationDeadline)
				db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ?`, item.TestDate.ID).Scan(&item.RegistrationCount)
				testDates = append(testDates, item)
			}
			tdRows.Close()
		}

		tmpl.Render(w, "courses/course_run_testdates.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":       run,
				"TestDates": testDates,
			},
		})
	}
}
