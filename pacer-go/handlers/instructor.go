package handlers

import (
	"database/sql"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"math"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"

	"pacer/models"
	"pacer/services"
)

// semesterRe is the required semester format: four-digit year, hyphen,
// uppercase SS (summer) or WS (winter), e.g. 2026-WS.
var semesterRe = regexp.MustCompile(`^\d{4}-(SS|WS)$`)

// requireInstructor checks that the current user is an instructor for the course.
// Returns course and courseUser or writes error and returns nil, nil.
func requireInstructor(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil
	}
	if cu == nil || !cu.IsInstructor {
		http.Error(w, "forbidden", http.StatusForbidden)
		return nil, nil
	}
	return course, cu
}

// requireCourseAccess grants access to the course-run area to any instructor
// of the course or to a staff user of the application. The assigned-instructor
// attribute does not yet scope access (see spec 002 non-goals).
func requireCourseAccess(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil
	}
	if (cu != nil && cu.IsInstructor) || user.IsStaff {
		return course, cu
	}
	http.Error(w, "forbidden", http.StatusForbidden)
	return nil, nil
}

// canManageRunArea reports whether the user may create or edit a course run
// or change a run's enrollments: any instructor of the course, or a staff
// user. Spec 005: everyone else may view the pages but not the controls.
func canManageRunArea(user *models.User, cu *models.CourseUser) bool {
	return (cu != nil && cu.IsInstructor) || user.IsStaff
}

// requireEnrollmentsPageAccess grants read access to a run's enrollments
// page and the course run forms to any course user — participant or
// instructor — and to a staff user. Changing enrollments or runs is a
// further step, gated by canManageRunArea.
func requireEnrollmentsPageAccess(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil
	}
	if user.IsStaff || (cu != nil && (cu.IsParticipant || cu.IsInstructor)) {
		return course, cu
	}
	http.Error(w, "forbidden", http.StatusForbidden)
	return nil, nil
}

// loadCourseRun loads a run of a course (with its assigned instructor),
// or an error (including sql.ErrNoRows).
func loadCourseRun(db *sql.DB, courseID, runID int64) (*models.CourseRun, error) {
	var run models.CourseRun
	var excludedJSON string
	var instructorEmail, instructorUsername, instructorFirst, instructorLast sql.NullString
	err := db.QueryRow(`
		SELECT cr.id, cr.course_id, cr.title, cr.semester, cr.study_program, cr.course_level,
		       cr.instructor_id, cr.status, cr.start_date, cr.end_date, cr.weeks, cr.excluded_weeks,
		       cr.test_date_count, cr.enrollment_open,
		       u.email, u.username, u.first_name, u.last_name
		FROM course_runs cr
		LEFT JOIN users u ON u.id = cr.instructor_id
		WHERE cr.id = ? AND cr.course_id = ?`, runID, courseID).Scan(
		&run.ID, &run.CourseID, &run.Title, &run.Semester, &run.StudyProgram, &run.CourseLevel,
		&run.InstructorID, &run.Status, &run.StartDate, &run.EndDate,
		&run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
		&instructorEmail, &instructorUsername, &instructorFirst, &instructorLast,
	)
	if err != nil {
		return nil, err
	}
	json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
	if run.InstructorID.Valid {
		run.Instructor = &models.User{
			ID: run.InstructorID.Int64, Email: instructorEmail.String, Username: instructorUsername.String,
			FirstName: instructorFirst.String, LastName: instructorLast.String,
		}
	}
	return &run, nil
}

// loadRunInstructorCandidates returns the assignable supervisors for a course
// run's instructor: every active staff user of the application together with
// every instructor of the course, de-duplicated and sorted by username.
func loadRunInstructorCandidates(db *sql.DB, courseID int64) ([]models.User, error) {
	rows, err := db.Query(`
		SELECT DISTINCT u.id, u.email, u.username, u.password, u.first_name, u.last_name,
		       u.is_staff, u.is_superuser, u.is_active, u.date_joined
		FROM users u
		LEFT JOIN course_users cu ON cu.user_id = u.id AND cu.course_id = ? AND cu.is_instructor = 1
		WHERE u.is_active = 1 AND (u.is_staff = 1 OR cu.is_instructor = 1)
		ORDER BY u.username`, courseID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var candidates []models.User
	for rows.Next() {
		var u models.User
		if err := rows.Scan(&u.ID, &u.Email, &u.Username, &u.Password, &u.FirstName, &u.LastName,
			&u.IsStaff, &u.IsSuperuser, &u.IsActive, &u.DateJoined); err != nil {
			return nil, err
		}
		candidates = append(candidates, u)
	}
	return candidates, rows.Err()
}

// InstructorDashboard shows the instructor dashboard.
func InstructorDashboard(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Stats
		var participantCount, requestCount, runCount int
		db.QueryRow(`SELECT COUNT(*) FROM course_users WHERE course_id = ? AND is_participant = 1`, course.ID).Scan(&participantCount)
		db.QueryRow(`SELECT COUNT(*) FROM course_access_requests WHERE course_id = ?`, course.ID).Scan(&requestCount)
		db.QueryRow(`SELECT COUNT(*) FROM course_runs WHERE course_id = ?`, course.ID).Scan(&runCount)

		tmpl.Render(w, "courses/instructor_dashboard.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"ParticipantCount": participantCount,
				"RequestCount":     requestCount,
				"RunCount":         runCount,
			},
		})
	}
}

// InstructorOverview shows participant progress table.
func InstructorOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Load participants
		rows, err := db.Query(`
			SELECT u.id, u.email, u.first_name, u.last_name,
			       cu2.pace, cu2.granted_at
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.course_id = ? AND cu2.is_participant = 1
			ORDER BY u.last_name, u.first_name`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type ParticipantRow struct {
			User      models.User
			Pace      string
			GrantedAt time.Time
			Status     string
			UnitsDone  int
			TotalUnits int
			Failed     int
		}

		// Get total units count
		var totalUnits int
		db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&totalUnits)

		pc := services.NewProgressCalculator(db, *course)
		var participants []ParticipantRow
		for rows.Next() {
			var p ParticipantRow
			if err := rows.Scan(&p.User.ID, &p.User.Email, &p.User.FirstName, &p.User.LastName,
				&p.Pace, &p.GrantedAt); err != nil {
				continue
			}
			p.TotalUnits = totalUnits

			// Count completed units
			db.QueryRow(`
				SELECT COUNT(*) FROM unit_progress up
				JOIN units u ON u.id = up.unit_id
				WHERE up.user_id = ? AND u.course_id = ? AND up.finished_at IS NOT NULL`,
				p.User.ID, course.ID).Scan(&p.UnitsDone)

			// Compute RAG status
			status, _ := pc.ParticipantStatus(p.User.ID, p.Pace)
			p.Status = status

			// A test counts as failed only when the student attended it and a
			// failing result was recorded, with no attended pass anywhere.
			db.QueryRow(`
				SELECT COUNT(DISTINCT t.id) FROM test_registrations tr
				JOIN tests t ON t.id = tr.test_id
				JOIN test_results res ON res.test_registration_id = tr.id
				WHERE tr.user_id = ? AND t.course_id = ? AND res.passed = 0 AND res.attended = 1
				  AND t.id NOT IN (
					  SELECT tr2.test_id FROM test_registrations tr2
					  JOIN test_results res2 ON res2.test_registration_id = tr2.id
					  WHERE tr2.user_id = ? AND res2.passed = 1 AND res2.attended = 1)`,
				p.User.ID, course.ID, p.User.ID).Scan(&p.Failed)

			participants = append(participants, p)
		}

		// CSV export
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="participants_%s.csv"`, slug))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Email", "First Name", "Last Name", "Pace", "Units Done", "Total Units", "Failed", "Status"})
			for _, p := range participants {
				cw.Write([]string{
					p.User.Email, p.User.FirstName, p.User.LastName,
					p.Pace,
					strconv.Itoa(p.UnitsDone),
					strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.Failed),
					p.Status,
				})
			}
			cw.Flush()
			return
		}

		tmpl.Render(w, "courses/participant_overview.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Participants": participants,
			},
		})
	}
}

// ManageAccessRequests shows pending access requests.
func ManageAccessRequests(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		rows, err := db.Query(`
			SELECT car.id, car.user_id, car.requested_at,
			       u.email, u.first_name, u.last_name
			FROM course_access_requests car
			JOIN users u ON u.id = car.user_id
			WHERE car.course_id = ?
			ORDER BY car.requested_at ASC`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type RequestRow struct {
			ID          int64
			User        models.User
			RequestedAt time.Time
		}
		var requests []RequestRow
		for rows.Next() {
			var req RequestRow
			rows.Scan(&req.ID, &req.User.ID, &req.RequestedAt,
				&req.User.Email, &req.User.FirstName, &req.User.LastName)
			requests = append(requests, req)
		}

		tmpl.Render(w, "courses/manage_access_requests.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Requests": requests,
			},
		})
	}
}

// ApproveAccessRequest approves a pending access request with pace.
func ApproveAccessRequest(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		reqIDStr := r.PathValue("id")
		reqID, _ := strconv.ParseInt(reqIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		pace := r.FormValue("pace")
		if pace == "" {
			pace = "normal"
		}

		// Get the request
		var userID int64
		err := db.QueryRow(`SELECT user_id FROM course_access_requests WHERE id = ? AND course_id = ?`,
			reqID, course.ID).Scan(&userID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Request not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/requests", http.StatusFound)
			return
		}

		// Create or update course_users
		_, err = db.Exec(`
			INSERT INTO course_users (user_id, course_id, is_participant, pace)
			VALUES (?, ?, 1, ?)
			ON CONFLICT(user_id, course_id) DO UPDATE SET
				is_participant = 1,
				pace = excluded.pace,
				updated_at = CURRENT_TIMESTAMP`,
			userID, course.ID, pace)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Error granting access."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/requests", http.StatusFound)
			return
		}

		// Delete the request
		db.Exec(`DELETE FROM course_access_requests WHERE id = ?`, reqID)

		SetFlash(w, FlashMessage{Type: "success", Message: "Access request approved."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/requests", http.StatusFound)
	}
}

// RejectAccessRequest deletes a pending access request.
func RejectAccessRequest(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		reqIDStr := r.PathValue("id")
		reqID, _ := strconv.ParseInt(reqIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		db.Exec(`DELETE FROM course_access_requests WHERE id = ? AND course_id = ?`, reqID, course.ID)
		SetFlash(w, FlashMessage{Type: "success", Message: "Access request rejected."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/requests", http.StatusFound)
	}
}

// ManageParticipants shows all course participants.
func ManageParticipants(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		rows, err := db.Query(`
			SELECT u.id, u.email, u.first_name, u.last_name,
			       cu2.id, cu2.is_participant, cu2.is_instructor, cu2.pace, cu2.granted_at
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.course_id = ? AND cu2.is_participant = 1
			ORDER BY u.last_name, u.first_name`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type ParticipantItem struct {
			User       models.User
			CourseUser models.CourseUser
		}
		var participants []ParticipantItem
		for rows.Next() {
			var item ParticipantItem
			rows.Scan(
				&item.User.ID, &item.User.Email, &item.User.FirstName, &item.User.LastName,
				&item.CourseUser.ID, &item.CourseUser.IsParticipant, &item.CourseUser.IsInstructor,
				&item.CourseUser.Pace, &item.CourseUser.GrantedAt,
			)
			participants = append(participants, item)
		}

		tmpl.Render(w, "courses/manage_participants.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Participants": participants,
			},
		})
	}
}

// RemoveParticipant removes the participant role from a user.
func RemoveParticipant(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		userIDStr := r.PathValue("id")
		targetUserID, _ := strconv.ParseInt(userIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Check if user is also instructor
		var cu models.CourseUser
		err := db.QueryRow(`SELECT id, is_instructor FROM course_users WHERE user_id = ? AND course_id = ?`,
			targetUserID, course.ID).Scan(&cu.ID, &cu.IsInstructor)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/participants", http.StatusFound)
			return
		}

		if cu.IsInstructor {
			// Only remove participant flag
			db.Exec(`UPDATE course_users SET is_participant = 0, updated_at = CURRENT_TIMESTAMP WHERE id = ?`, cu.ID)
		} else {
			// Delete entirely
			db.Exec(`DELETE FROM course_users WHERE id = ?`, cu.ID)
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Participant removed."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/participants", http.StatusFound)
	}
}

// ChangeParticipantPace changes the pace for a participant.
func ChangeParticipantPace(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		userIDStr := r.PathValue("id")
		targetUserID, _ := strconv.ParseInt(userIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		pace := r.FormValue("pace")

		db.Exec(`UPDATE course_users SET pace = ?, updated_at = CURRENT_TIMESTAMP WHERE user_id = ? AND course_id = ?`,
			pace, targetUserID, course.ID)

		SetFlash(w, FlashMessage{Type: "success", Message: "Pace updated."})
		http.Redirect(w, r, "/courses/"+slug+"/instructor/participants", http.StatusFound)
	}
}

// DetailRun is one enrolled course run of a participant, with its status.
type DetailRun struct {
	Run       models.CourseRun
	Sequence  int
}

// DetailUnit is one unit with recorded progress for a participant.
type DetailUnit struct {
	Unit            models.Unit
	Finished        bool
	FinishedAt      *time.Time
	StartedAt       *time.Time
}

// DetailSitting is one test registration of a participant, with its recorded
// result (attended, score, pass/fail, note) when one exists.
type DetailSitting struct {
	Test            models.Test
	TestDate        time.Time
	HasResult       bool
	Attended        string // "yes" or "no" as recorded; "—" when awaiting
	Score           string // percentage as recorded; "—" when absent or awaiting
	Result          string // "passed", "failed" or "awaiting"; "—" when ungraded
	Notes           string
}

// ParticipantDetail is the read-only detail page for a single participant:
// the same headline figures as the run overview, the course runs they are
// enrolled in, their finished and in-progress units, and their full test
// history. It changes nothing.
func ParticipantDetail(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		participantID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// The target must be a participant of this course.
		var participant models.User
		var pace string
		err := db.QueryRow(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name, COALESCE(cu.pace, '')
			FROM users u
			JOIN course_users cu ON cu.user_id = u.id AND cu.course_id = ?
			WHERE u.id = ? AND cu.is_participant = 1`, course.ID, participantID).Scan(
			&participant.ID, &participant.Email, &participant.Username,
			&participant.FirstName, &participant.LastName, &pace)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		if pace == "" {
			pace = "normal"
		}

		now := time.Now()

		type Stats struct {
			CourseRunsCount       int
			UnitsDone             int
			TotalUnits            int
			TestsPassed           int
			TotalTests            int
			Failed                int
			OpenFailures          *int // nil when there is no next test
			DaysSinceLastAttended *int // nil when never attended
			RegisteredAhead       bool
			NextTest              string // "N. Title" or "None"
			Pace                  string
			Status                string
		}
		stats := Stats{Pace: pace}

		db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&stats.TotalUnits)
		db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id = ?`, course.ID).Scan(&stats.TotalTests)

		// Same figures as the run overview (spec 003), aggregated over the
		// participant's whole history in the course.
		db.QueryRow(`
			SELECT COUNT(*) FROM course_run_enrollments cre
			JOIN course_runs cr ON cr.id = cre.course_run_id
			WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'DEMO'`,
			participant.ID, course.ID).Scan(&stats.CourseRunsCount)

		db.QueryRow(`
			SELECT COUNT(*) FROM unit_progress up
			JOIN units u ON u.id = up.unit_id
			WHERE up.user_id = ? AND u.course_id = ? AND up.finished_at IS NOT NULL`,
			participant.ID, course.ID).Scan(&stats.UnitsDone)

		db.QueryRow(`
			SELECT COUNT(DISTINCT t.id) FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.user_id = ? AND t.course_id = ? AND res.passed = 1 AND res.attended = 1`,
			participant.ID, course.ID).Scan(&stats.TestsPassed)

		db.QueryRow(`
			SELECT COUNT(*) FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.user_id = ? AND t.course_id = ? AND res.passed = 0 AND res.attended = 1`,
			participant.ID, course.ID).Scan(&stats.Failed)

		// Next test and the open failures of that test.
		if nextID, ok := nextUnpassedTestID(db, course.ID, participant.ID); ok {
			var open int
			db.QueryRow(`
				SELECT COUNT(*) FROM test_registrations tr
				JOIN test_results res ON res.test_registration_id = tr.id
				WHERE tr.user_id = ? AND tr.test_id = ? AND res.passed = 0 AND res.attended = 1`,
				participant.ID, nextID).Scan(&open)
			stats.OpenFailures = &open
			var num int
			var title string
			if err := db.QueryRow(`SELECT running_number, title FROM tests WHERE id = ?`, nextID).
				Scan(&num, &title); err == nil {
				stats.NextTest = fmt.Sprintf("%d. %s", num, title)
			}
		}
		if stats.NextTest == "" {
			stats.NextTest = "None"
		}

		// Last attended test date and registrations still in the future.
		var lastAttended time.Time
		attendedAny := false
		dateRows, err := db.Query(`
			SELECT td.scheduled_at, COALESCE(res.attended, 0)
			FROM test_registrations tr
			JOIN test_dates td ON td.id = tr.test_date_id
			JOIN tests t ON t.id = tr.test_id
			LEFT JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.user_id = ? AND t.course_id = ?`, participant.ID, course.ID)
		if err == nil {
			for dateRows.Next() {
				var d time.Time
				var attended int
				if err := dateRows.Scan(&d, &attended); err != nil {
					break
				}
				if attended == 1 && d.After(lastAttended) {
					lastAttended = d
					attendedAny = true
				}
				if d.After(now) {
					stats.RegisteredAhead = true
				}
			}
			dateRows.Close()
			if attendedAny {
				days := wholeDaysSince(lastAttended, now)
				stats.DaysSinceLastAttended = &days
			}
		}

		pc := services.NewProgressCalculator(db, *course)
		status, _ := pc.ParticipantStatus(participant.ID, pace)
		stats.Status = status

		// Course runs the participant is enrolled in, in sequence order.
		runRows, err := db.Query(`
			SELECT cr.id, cr.course_id, cr.title, cr.semester, cr.study_program, cr.course_level,
			       cr.instructor_id, cr.status, cr.start_date, cr.end_date, cr.weeks,
			       cr.excluded_weeks, cr.test_date_count, cr.enrollment_open, cre.sequence
			FROM course_run_enrollments cre
			JOIN course_runs cr ON cr.id = cre.course_run_id
			WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'DEMO'
			ORDER BY cre.sequence ASC, cr.id ASC`, participant.ID, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var runs []DetailRun
		for runRows.Next() {
			var item DetailRun
			var excludedJSON string
			if err := runRows.Scan(
				&item.Run.ID, &item.Run.CourseID, &item.Run.Title, &item.Run.Semester,
				&item.Run.StudyProgram, &item.Run.CourseLevel, &item.Run.InstructorID,
				&item.Run.Status, &item.Run.StartDate, &item.Run.EndDate, &item.Run.Weeks,
				&excludedJSON, &item.Run.TestDateCount, &item.Run.EnrollmentOpen, &item.Sequence,
			); err != nil {
				runRows.Close()
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
			json.Unmarshal([]byte(excludedJSON), &item.Run.ExcludedWeeks)
			runs = append(runs, item)
		}
		runRows.Close()

		// Units with recorded progress: finished ones with their finish date,
		// started-but-not-finished ones as in progress.
		unitRows, err := db.Query(`
			SELECT u.id, u.course_id, u.running_number, u.title, u.created_at, u.updated_at,
			       up.finished_at, up.started_at
			FROM unit_progress up
			JOIN units u ON u.id = up.unit_id
			WHERE up.user_id = ? AND u.course_id = ?
			ORDER BY u.running_number ASC`, participant.ID, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var units []DetailUnit
		for unitRows.Next() {
			var item DetailUnit
			var finishedAt, startedAt sql.NullTime
			if err := unitRows.Scan(
				&item.Unit.ID, &item.Unit.CourseID, &item.Unit.RunningNumber, &item.Unit.Title,
				&item.Unit.CreatedAt, &item.Unit.UpdatedAt, &finishedAt, &startedAt,
			); err != nil {
				unitRows.Close()
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
			if finishedAt.Valid {
				t := finishedAt.Time
				item.Finished = true
				item.FinishedAt = &t
			}
			if startedAt.Valid {
				t := startedAt.Time
				item.StartedAt = &t
			}
			units = append(units, item)
		}
		unitRows.Close()

		// Test history: one row per registration, over the whole history.
		sittingRows, err := db.Query(`
			SELECT t.id, t.course_id, t.running_number, t.title, t.description, t.after_unit_id,
			       td.scheduled_at,
			       CASE WHEN res.id IS NULL THEN 0 ELSE 1 END,
			       res.attended, res.percentage, res.passed, res.notes
			FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			JOIN test_dates td ON td.id = tr.test_date_id
			LEFT JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.user_id = ? AND t.course_id = ?
			ORDER BY td.scheduled_at ASC, t.running_number ASC, tr.id ASC`, participant.ID, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var sittings []DetailSitting
		for sittingRows.Next() {
			var item DetailSitting
			var hasResult int
			var attended, passed sql.NullInt64
			var percentage sql.NullFloat64
			var notes sql.NullString
			if err := sittingRows.Scan(
				&item.Test.ID, &item.Test.CourseID, &item.Test.RunningNumber, &item.Test.Title,
				&item.Test.Description, &item.Test.AfterUnitID,
				&item.TestDate, &hasResult, &attended, &percentage, &passed, &notes,
			); err != nil {
				sittingRows.Close()
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
			item.Notes = notes.String
			if hasResult == 0 {
				// Registered, no result recorded yet.
				item.Attended = "—"
				item.Score = "—"
				item.Result = "awaiting"
				sittings = append(sittings, item)
				continue
			}
			if attended.Int64 == 0 {
				// A no-show is shown as recorded: absent, never a pass or fail.
				item.Attended = "no"
				item.Score = "—"
				item.Result = "—"
				sittings = append(sittings, item)
				continue
			}
			item.Attended = "yes"
			if percentage.Valid {
				item.Score = FormatPct(percentage.Float64)
			} else {
				item.Score = "—"
			}
			if passed.Valid {
				if passed.Int64 == 1 {
					item.Result = "passed"
				} else {
					item.Result = "failed"
				}
			} else {
				item.Result = "—"
			}
			sittings = append(sittings, item)
		}
		sittingRows.Close()

		tmpl.Render(w, "courses/participant_detail.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Participant": participant,
				"Stats":       stats,
				"Runs":        runs,
				"Units":       units,
				"Sittings":    sittings,
			},
		})
	}
}

// ManageCourseRuns shows the course runs list: every run of the course in one
// table, sorted by semester (newest first, unset last), then study program and
// course level, with optional status and scope filters.
func ManageCourseRuns(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireCourseAccess(w, r, db, slug)
		if course == nil {
			return
		}

		// Filters. Defaults: every status, all runs — the unfiltered list.
		statusFilter := strings.ToLower(strings.TrimSpace(r.URL.Query().Get("status")))
		if statusFilter == "" {
			statusFilter = "all"
		}
		scope := strings.ToLower(strings.ReplaceAll(r.URL.Query().Get("scope"), " ", ""))
		if scope == "" {
			scope = "all"
		}

		where := "cr.course_id = ?"
		args := []any{course.ID}
		switch statusFilter {
		case "active", "completed", "demo":
			where += " AND cr.status = ?"
			args = append(args, strings.ToUpper(statusFilter))
		default:
			statusFilter = "all"
		}
		if scope == "my" {
			where += " AND cr.instructor_id = ?"
			args = append(args, user.ID)
		}

		rows, err := db.Query(`
			SELECT cr.id, cr.course_id, cr.title, cr.semester, cr.study_program, cr.course_level,
			       cr.instructor_id, cr.status, cr.start_date, cr.end_date, cr.weeks,
			       cr.excluded_weeks, cr.test_date_count, cr.enrollment_open,
			       u.id, u.email, u.username, u.first_name, u.last_name
			FROM course_runs cr
			LEFT JOIN users u ON u.id = cr.instructor_id
			WHERE ` + where + `
			ORDER BY (cr.semester = '') ASC, cr.semester DESC, cr.study_program ASC, cr.course_level ASC, cr.id ASC`, args...)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		type RunItem struct {
			Run             models.CourseRun
			TestDateCount   int
			EnrollmentCount int
		}
		var runItems []RunItem
		for rows.Next() {
			var item RunItem
			var excludedJSON string
			var instructorID sql.NullInt64
			var instructorEmail, instructorUsername, instructorFirst, instructorLast sql.NullString
			if err := rows.Scan(
				&item.Run.ID, &item.Run.CourseID, &item.Run.Title, &item.Run.Semester, &item.Run.StudyProgram,
				&item.Run.CourseLevel, &item.Run.InstructorID, &item.Run.Status, &item.Run.StartDate, &item.Run.EndDate,
				&item.Run.Weeks, &excludedJSON, &item.Run.TestDateCount, &item.Run.EnrollmentOpen,
				&instructorID, &instructorEmail, &instructorUsername, &instructorFirst, &instructorLast,
			); err != nil {
				continue
			}
			json.Unmarshal([]byte(excludedJSON), &item.Run.ExcludedWeeks)
			if item.Run.InstructorID.Valid {
				item.Run.Instructor = &models.User{
					ID: item.Run.InstructorID.Int64, Email: instructorEmail.String, Username: instructorUsername.String,
					FirstName: instructorFirst.String, LastName: instructorLast.String,
				}
			}
			db.QueryRow(`SELECT COUNT(*) FROM test_dates WHERE course_run_id = ?`, item.Run.ID).Scan(&item.TestDateCount)
			// Enrolled: progression figures exclude staff-role users, and an
			// enrollment made in a Demo run contributes no figure at all.
			if item.Run.Status == models.RunStatusDemo {
				item.EnrollmentCount = 0
			} else {
				db.QueryRow(`
					SELECT COUNT(*) FROM course_run_enrollments cre
					JOIN users u ON u.id = cre.user_id
					WHERE cre.course_run_id = ? AND u.is_staff = 0`, item.Run.ID).Scan(&item.EnrollmentCount)
			}

			runItems = append(runItems, item)
		}

		tmpl.Render(w, "courses/manage_course_runs.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"CourseRuns":   runItems,
				"StatusFilter": statusFilter,
				"Scope":        scope,
			},
		})
	}
}

func courseRunListURL(slug string) string {
	return "/courses/" + slug + "/instructor/courseruns"
}

func courseRunOverviewURL(slug string, runID int64) string {
	return "/courses/" + slug + "/instructor/courseruns/" + strconv.FormatInt(runID, 10) + "/overview"
}

func courseRunEnrollmentsURL(slug string, runID int64) string {
	return "/courses/" + slug + "/instructor/courseruns/" + strconv.FormatInt(runID, 10) + "/enrollments"
}

// RunParticipant is a user enrolled in a course run, with their course role.
type RunParticipant struct {
	EnrollmentID int64
	User         models.User
	Pace         string
	// MoveCandidates are the runs offered as "move to another run"
	// destinations: every course run the participant is not already enrolled
	// in (never the run they are being moved from, never a run they hold).
	MoveCandidates []MoveCandidate
}

// MoveCandidate is a run offered as a move destination: its id and title.
type MoveCandidate struct {
	ID    int64
	Title string
}

// loadCourseRunMoveCandidates returns every run of the course (any status) as
// a potential move destination, in offering order.
func loadCourseRunMoveCandidates(db *sql.DB, courseID int64) ([]MoveCandidate, error) {
	rows, err := db.Query(`
		SELECT id, title FROM course_runs
		WHERE course_id = ?
		ORDER BY start_date ASC, id ASC`, courseID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var candidates []MoveCandidate
	for rows.Next() {
		var c MoveCandidate
		if err := rows.Scan(&c.ID, &c.Title); err != nil {
			return nil, err
		}
		candidates = append(candidates, c)
	}
	return candidates, rows.Err()
}

// loadRunEnrolledParticipants returns exactly the users enrolled in the given
// run, in name then username order. With includeStaff false, staff-role users
// are excluded — a staff-role participant never appears on a run's overview.
func loadRunEnrolledParticipants(db *sql.DB, courseID, runID int64, includeStaff bool) ([]RunParticipant, error) {
	whereStaff := ""
	if !includeStaff {
		whereStaff = " AND u.is_staff = 0"
	}
	rows, err := db.Query(`
		SELECT cre.id, u.id, u.email, u.username, u.first_name, u.last_name,
		       COALESCE(cu.pace, '')
		FROM course_run_enrollments cre
		JOIN users u ON u.id = cre.user_id
		LEFT JOIN course_users cu ON cu.user_id = u.id AND cu.course_id = ?
		WHERE cre.course_run_id = ?`+whereStaff+`
		ORDER BY u.last_name ASC, u.first_name ASC, u.username ASC`, courseID, runID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var participants []RunParticipant
	for rows.Next() {
		var p RunParticipant
		if err := rows.Scan(&p.EnrollmentID, &p.User.ID, &p.User.Email, &p.User.Username,
			&p.User.FirstName, &p.User.LastName, &p.Pace); err != nil {
			return nil, err
		}
		participants = append(participants, p)
	}
	return participants, rows.Err()
}

// EnrollCandidate is a course participant who is not yet in the run, offered
// for enrollment on the run's enrollments page.
type EnrollCandidate struct {
	CourseUserID int64
	Username     string
	Email        string
}

// loadRunEnrollCandidates returns the course's participants who are not
// already enrolled in the run, in name then username order.
func loadRunEnrollCandidates(db *sql.DB, courseID, runID int64) ([]EnrollCandidate, error) {
	rows, err := db.Query(`
		SELECT cu.id, u.username, u.email
		FROM course_users cu
		JOIN users u ON u.id = cu.user_id
		WHERE cu.course_id = ? AND cu.is_participant = 1
		  AND NOT EXISTS (SELECT 1 FROM course_run_enrollments cre
		                   WHERE cre.course_run_id = ? AND cre.user_id = cu.user_id)
		ORDER BY u.last_name ASC, u.first_name ASC, u.username ASC`, courseID, runID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var candidates []EnrollCandidate
	for rows.Next() {
		var c EnrollCandidate
		if err := rows.Scan(&c.CourseUserID, &c.Username, &c.Email); err != nil {
			return nil, err
		}
		candidates = append(candidates, c)
	}
	return candidates, rows.Err()
}

// ParticipantStatusLabel maps the RAG participant status to its display label:
// on track (green), behind (yellow), at risk (red).
func ParticipantStatusLabel(status string) string {
	switch status {
	case services.ParticipantYellow:
		return "Behind"
	case services.ParticipantRed:
		return "At risk"
	default:
		return "On track"
	}
}

// wholeDaysSince returns the number of whole days between the day containing
// t and the day containing now (0 when t is after now) — a test attended
// 30 days ago reads as 30 regardless of the time of day it was recorded.
func wholeDaysSince(t, now time.Time) int {
	t = t.UTC()
	now = now.UTC()
	start := time.Date(t.Year(), t.Month(), t.Day(), 0, 0, 0, 0, time.UTC)
	end := time.Date(now.Year(), now.Month(), now.Day(), 0, 0, 0, 0, time.UTC)
	days := int(end.Sub(start) / (24 * time.Hour))
	if days < 0 {
		days = 0
	}
	return days
}

// CourseRunOverview is the run's own overview: exactly the participants
// enrolled in this run, each with their per-participant progress figures,
// plus a per-test summary of which test each participant has next.
func CourseRunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireCourseAccess(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadCourseRun(db, course.ID, runID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Staff-role users never appear on a run's overview, even when
		// genuinely enrolled.
		participants, err := loadRunEnrolledParticipants(db, course.ID, run.ID, false)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		now := time.Now()

		var totalUnits, totalTests int
		db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&totalUnits)
		db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id = ?`, course.ID).Scan(&totalTests)

		type OverviewRow struct {
			User                  models.User
			Pace                  string
			CourseRunsCount       int
			UnitsDone             int
			TotalUnits            int
			TestsPassed           int
			TotalTests            int
			Failed                int  // total failed sittings across the whole history
			OpenFailures          *int // failed sittings of the next test; nil when there is no next test
			DaysSinceLastAttended *int // whole days since the last attended test; nil when never attended
			RegisteredAhead       bool // at least one registration on a date still in the future
			Status                string
			nextTestID            int64 // 0 when the participant has passed every test
		}

		pc := services.NewProgressCalculator(db, *course)
		rows := make([]OverviewRow, 0, len(participants))
		for _, p := range participants {
			pace := p.Pace
			if pace == "" {
				pace = "normal"
			}
			row := OverviewRow{User: p.User, Pace: pace, TotalUnits: totalUnits, TotalTests: totalTests}

			// Course runs: the number of (non-Demo) runs of this course the
			// participant is enrolled in — the same figure on every run's overview.
			db.QueryRow(`
				SELECT COUNT(*) FROM course_run_enrollments cre
				JOIN course_runs cr ON cr.id = cre.course_run_id
				WHERE cre.user_id = ? AND cr.course_id = ? AND cr.status != 'DEMO'`,
				p.User.ID, course.ID).Scan(&row.CourseRunsCount)

			db.QueryRow(`
				SELECT COUNT(*) FROM unit_progress up
				JOIN units u ON u.id = up.unit_id
				WHERE up.user_id = ? AND u.course_id = ? AND up.finished_at IS NOT NULL`,
				p.User.ID, course.ID).Scan(&row.UnitsDone)

			// Test figures are aggregated by test number across every run the
			// participant is enrolled in: a result recorded in one run counts
			// toward the same course progress as one recorded in another.
			db.QueryRow(`
				SELECT COUNT(DISTINCT t.id) FROM test_registrations tr
				JOIN tests t ON t.id = tr.test_id
				JOIN test_results res ON res.test_registration_id = tr.id
				WHERE tr.user_id = ? AND t.course_id = ? AND res.passed = 1 AND res.attended = 1`,
				p.User.ID, course.ID).Scan(&row.TestsPassed)

			// Test failures: the total number of failed sittings — every test
			// the participant attended that was graded as failing. Failing the
			// same test twice counts twice, and a test that was failed and
			// later passed still counts its failures.
			db.QueryRow(`
				SELECT COUNT(*) FROM test_registrations tr
				JOIN tests t ON t.id = tr.test_id
				JOIN test_results res ON res.test_registration_id = tr.id
				WHERE tr.user_id = ? AND t.course_id = ? AND res.passed = 0 AND res.attended = 1`,
				p.User.ID, course.ID).Scan(&row.Failed)

			// Open failures: the failed sittings of the participant's next test
			// (the test they are currently trying to pass). Left nil when they
			// have passed every test and have no next test.
			if nextID, ok := nextUnpassedTestID(db, course.ID, p.User.ID); ok {
				row.nextTestID = nextID
				var open int
				db.QueryRow(`
					SELECT COUNT(*) FROM test_registrations tr
					JOIN test_results res ON res.test_registration_id = tr.id
					WHERE tr.user_id = ? AND tr.test_id = ? AND res.passed = 0 AND res.attended = 1`,
					p.User.ID, nextID).Scan(&open)
				row.OpenFailures = &open
			}

			// Dates of the participant's test registrations, whole history in
			// the course: the most recent attended one feeds "days since last
			// attended" (a no-show does not count), and any date still in the
			// future sets "registered ahead".
			var lastAttended time.Time
			attendedAny := false
			dateRows, err := db.Query(`
				SELECT td.scheduled_at, COALESCE(res.attended, 0)
				FROM test_registrations tr
				JOIN test_dates td ON td.id = tr.test_date_id
				JOIN tests t ON t.id = tr.test_id
				LEFT JOIN test_results res ON res.test_registration_id = tr.id
				WHERE tr.user_id = ? AND t.course_id = ?`, p.User.ID, course.ID)
			if err == nil {
				for dateRows.Next() {
					var d time.Time
					var attended int
					if err := dateRows.Scan(&d, &attended); err != nil {
						break
					}
					if attended == 1 && d.After(lastAttended) {
						lastAttended = d
						attendedAny = true
					}
					if d.After(now) {
						row.RegisteredAhead = true
					}
				}
				dateRows.Close()
				if attendedAny {
					days := wholeDaysSince(lastAttended, now)
					row.DaysSinceLastAttended = &days
				}
			}

			status, _ := pc.ParticipantStatus(p.User.ID, pace)
			row.Status = status

			rows = append(rows, row)
		}

		// Next-test summary: for every test of the course, in order, how many
		// of this run's participants have it next, and of those how many have
		// already failed it at least once.
		type NextTestSummaryRow struct {
			Test   models.Test
			UpNext int
			Retry  int
		}
		testRows, err := db.Query(`
			SELECT id, course_id, running_number, title, description, after_unit_id
			FROM tests WHERE course_id = ?
			ORDER BY running_number ASC, id ASC`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var tests []models.Test
		for testRows.Next() {
			var t models.Test
			if err := testRows.Scan(&t.ID, &t.CourseID, &t.RunningNumber, &t.Title, &t.Description, &t.AfterUnitID); err != nil {
				testRows.Close()
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
			tests = append(tests, t)
		}
		testRows.Close()

		summary := make([]NextTestSummaryRow, 0, len(tests))
		for _, t := range tests {
			row := NextTestSummaryRow{Test: t}
			for _, pr := range rows {
				if pr.nextTestID == t.ID {
					row.UpNext++
					if pr.OpenFailures != nil && *pr.OpenFailures > 0 {
						row.Retry++
					}
				}
			}
			summary = append(summary, row)
		}

		// CSV export
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="run_%d_participants.csv"`, run.ID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Email", "Username", "Course Runs", "Units Done", "Total Units", "Tests Passed", "Total Tests",
				"Test Failures", "Open Failures", "Days Since Last Attended", "Registered Ahead", "Status"})
			for _, p := range rows {
				openFailures, daysSince, ahead := "—", "—", ""
				if p.OpenFailures != nil {
					openFailures = strconv.Itoa(*p.OpenFailures)
				}
				if p.DaysSinceLastAttended != nil {
					daysSince = strconv.Itoa(*p.DaysSinceLastAttended)
				}
				if p.RegisteredAhead {
					ahead = "✓"
				}
				cw.Write([]string{
					p.User.Email, p.User.Username,
					strconv.Itoa(p.CourseRunsCount),
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.TestsPassed), strconv.Itoa(p.TotalTests),
					strconv.Itoa(p.Failed), openFailures, daysSince, ahead,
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
				"Participants": rows,
				"Summary":      summary,
			},
		})
	}
}

// CourseRunEnrollments is the run's enrollments page: its enrolled roster and,
// for an instructor of the course or a staff user, the enroll/move/remove
// controls. Everyone else sees the roster without the controls and is told
// why (spec 005).
func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireEnrollmentsPageAccess(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadCourseRun(db, course.ID, runID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// The enrollments roster keeps everyone enrolled, staff included (see
		// spec 003 non-goals); the overview excludes them.
		participants, err := loadRunEnrolledParticipants(db, course.ID, run.ID, true)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		candidates, err := loadRunEnrollCandidates(db, course.ID, run.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		// Move destinations per participant: every course run they are not
		// already enrolled in. A participant is never enrolled in the same
		// run twice, and no move control is offered when there is no destination.
		moveRuns, err := loadCourseRunMoveCandidates(db, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		enrolledByUser := make(map[int64]map[int64]bool)
		enrRows, err := db.Query(`
			SELECT user_id, course_run_id FROM course_run_enrollments
			WHERE course_run_id IN (SELECT id FROM course_runs WHERE course_id = ?)`, course.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		for enrRows.Next() {
			var uid, rid int64
			if err := enrRows.Scan(&uid, &rid); err != nil {
				enrRows.Close()
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
			if enrolledByUser[uid] == nil {
				enrolledByUser[uid] = make(map[int64]bool)
			}
			enrolledByUser[uid][rid] = true
		}
		enrRows.Close()

		for i := range participants {
			enrolled := enrolledByUser[participants[i].User.ID]
			for _, mr := range moveRuns {
				if !enrolled[mr.ID] {
					participants[i].MoveCandidates = append(participants[i].MoveCandidates, mr)
				}
			}
		}

		tmpl.Render(w, "courses/course_run_enrollments.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":          run,
				"Participants": participants,
				"Candidates":   candidates,
				"CanManage":    canManageRunArea(user, cu),
			},
		})
	}
}

// CourseRunEnrollPost enrolls a course participant in the run.
func CourseRunEnrollPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)

		course, cu := requireEnrollmentsPageAccess(w, r, db, slug)
		if course == nil {
			return
		}
		if !canManageRunArea(user, cu) {
			flashAndBack(w, r, "Only instructors can change enrollments.", courseRunEnrollmentsURL(slug, runID))
			return
		}

		run, err := loadCourseRun(db, course.ID, runID)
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
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}

		// Sequence: position after the user's existing enrollments in this course.
		var seq int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id IN (SELECT id FROM course_runs WHERE course_id = ?)`,
			userID, course.ID).Scan(&seq)

		if _, err := db.Exec(`
			INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id, sequence)
			VALUES (?, ?, ?)`, userID, run.ID, seq+1); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll participant."})
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, run.Title)})
		http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
	}
}

// CourseRunRemovePost removes a participant's enrollment in the run.
func CourseRunRemovePost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		enrollmentID, _ := strconv.ParseInt(r.PathValue("enrollmentID"), 10, 64)

		course, cu := requireEnrollmentsPageAccess(w, r, db, slug)
		if course == nil {
			return
		}
		if !canManageRunArea(user, cu) {
			flashAndBack(w, r, "Only instructors can change enrollments.", courseRunEnrollmentsURL(slug, runID))
			return
		}

		run, err := loadCourseRun(db, course.ID, runID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		var username string
		err = db.QueryRow(`
			SELECT u.username FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.id = ? AND cre.course_run_id = ?`, enrollmentID, run.ID).Scan(&username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Enrollment not found."})
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}

		if _, err := db.Exec(`DELETE FROM course_run_enrollments WHERE id = ? AND course_run_id = ?`,
			enrollmentID, run.ID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not remove participant."})
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, run.Title)})
		http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
	}
}

// CourseRunMovePost moves a participant's enrollment from this run to another
// run of the same course. Every previously recorded test result stays intact:
// only the enrollment association changes.
func CourseRunMovePost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		enrollmentID, _ := strconv.ParseInt(r.PathValue("enrollmentID"), 10, 64)

		course, cu := requireEnrollmentsPageAccess(w, r, db, slug)
		if course == nil {
			return
		}
		if !canManageRunArea(user, cu) {
			flashAndBack(w, r, "Only instructors can change enrollments.", courseRunEnrollmentsURL(slug, runID))
			return
		}

		run, err := loadCourseRun(db, course.ID, runID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		var userID int64
		var username string
		err = db.QueryRow(`
			SELECT cre.user_id, u.username FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.id = ? AND cre.course_run_id = ?`, enrollmentID, run.ID).Scan(&userID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Enrollment not found."})
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		targetRunID, _ := strconv.ParseInt(r.FormValue("target_run_id"), 10, 64)

		// The destination must be another run of the same course that the
		// participant is not already enrolled in.
		targetRun, err := loadCourseRun(db, course.ID, targetRunID)
		if err != nil || targetRun.ID == run.ID {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid destination run."})
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}
		var already int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`,
			userID, targetRun.ID).Scan(&already)
		if already > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant is already enrolled in that run."})
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}

		if _, err := db.Exec(`DELETE FROM course_run_enrollments WHERE id = ? AND course_run_id = ?`,
			enrollmentID, run.ID); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not move participant."})
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}

		// Sequence: position after the user's existing enrollments in this course.
		var seq int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id IN (SELECT id FROM course_runs WHERE course_id = ?)`,
			userID, course.ID).Scan(&seq)
		if _, err := db.Exec(`
			INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id, sequence)
			VALUES (?, ?, ?)`, userID, targetRun.ID, seq+1); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not move participant."})
			http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s to %s.", username, targetRun.Title)})
		http.Redirect(w, r, courseRunEnrollmentsURL(slug, runID), http.StatusFound)
	}
}

func flashAndBack(w http.ResponseWriter, r *http.Request, message, url string) {
	SetFlash(w, FlashMessage{Type: "error", Message: message})
	http.Redirect(w, r, url, http.StatusFound)
}

// parseExcludedWeeks parses the comma-separated week numbers from the form.
func parseExcludedWeeks(value string) []int {
	var weeks []int
	for _, part := range strings.Split(value, ",") {
		if n, err := strconv.Atoi(strings.TrimSpace(part)); err == nil && n > 0 {
			weeks = append(weeks, n)
		}
	}
	return weeks
}

// instructorIDOrZero returns the run's assigned instructor ID, or 0 when unset.
func instructorIDOrZero(run *models.CourseRun) int64 {
	if run.InstructorID.Valid {
		return run.InstructorID.Int64
	}
	return 0
}

func excludedWeeksText(weeks models.ExcludedWeeks) string {
	if len(weeks) == 0 {
		return ""
	}
	parts := make([]string, len(weeks))
	for i, wk := range weeks {
		parts[i] = strconv.Itoa(wk)
	}
	return strings.Join(parts, ", ")
}

// CourseRunCreateForm shows the create course run form.
func CourseRunCreateForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireEnrollmentsPageAccess(w, r, db, slug)
		if course == nil {
			return
		}

		canManage := canManageRunArea(user, cu)
		var candidates []models.User
		if canManage {
			var err error
			candidates, err = loadRunInstructorCandidates(db, course.ID)
			if err != nil {
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
		}

		run := models.CourseRun{
			Status:        models.RunStatusActive,
			Weeks:         12,
			TestDateCount: 6,
		}

		tmpl.Render(w, "courses/course_run_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":                  run,
				"Candidates":           candidates,
				"IsEdit":               false,
				"SelectedInstructorID": int64(0),
				"ExcludedWeeksText":    "",
				"CanManage":            canManage,
			},
		})
	}
}

// CourseRunCreatePost creates a course run and redirects to the list.
func CourseRunCreatePost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		course, cu := requireEnrollmentsPageAccess(w, r, db, slug)
		if course == nil {
			return
		}
		if !canManageRunArea(user, cu) {
			flashAndBack(w, r, "Only instructors can change enrollments.", courseRunListURL(slug)+"/new")
			return
		}

		if !saveRunForm(db, w, r, course, 0, courseRunListURL(slug)+"/new") {
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run created."})
		http.Redirect(w, r, courseRunListURL(slug), http.StatusFound)
	}
}

// CourseRunEditForm shows the edit form for a course run.
func CourseRunEditForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireEnrollmentsPageAccess(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadCourseRun(db, course.ID, runID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		canManage := canManageRunArea(user, cu)
		var candidates []models.User
		if canManage {
			candidates, err = loadRunInstructorCandidates(db, course.ID)
			if err != nil {
				http.Error(w, "db error", http.StatusInternalServerError)
				return
			}
		}

		// The run's currently assigned instructor is always among the options,
		// even if they are no longer a staff user or a course instructor.
		if run.InstructorID.Valid {
			known := false
			for _, c := range candidates {
				if c.ID == run.InstructorID.Int64 {
					known = true
					break
				}
			}
			if !known {
				var u models.User
				err := db.QueryRow(`
					SELECT id, email, username, password, first_name, last_name,
					       is_staff, is_superuser, is_active, date_joined
					FROM users WHERE id = ?`, run.InstructorID.Int64).Scan(
					&u.ID, &u.Email, &u.Username, &u.Password, &u.FirstName, &u.LastName,
					&u.IsStaff, &u.IsSuperuser, &u.IsActive, &u.DateJoined)
				if err == nil {
					candidates = append(candidates, u)
				}
			}
		}

		tmpl.Render(w, "courses/course_run_form.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":                  run,
				"Candidates":           candidates,
				"IsEdit":               true,
				"SelectedInstructorID": instructorIDOrZero(run),
				"ExcludedWeeksText":    excludedWeeksText(run.ExcludedWeeks),
				"CanManage":            canManage,
			},
		})
	}
}

// CourseRunEditPost updates a course run and redirects to the list.
func CourseRunEditPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)

		course, cu := requireEnrollmentsPageAccess(w, r, db, slug)
		if course == nil {
			return
		}
		if !canManageRunArea(user, cu) {
			flashAndBack(w, r, "Only instructors can change enrollments.", courseRunListURL(slug)+"/"+strconv.FormatInt(runID, 10)+"/edit")
			return
		}

		if _, err := loadCourseRun(db, course.ID, runID); err != nil {
			http.NotFound(w, r)
			return
		}

		if !saveRunForm(db, w, r, course, runID, courseRunListURL(slug)+"/"+strconv.FormatInt(runID, 10)+"/edit") {
			return
		}

		SetFlash(w, FlashMessage{Type: "success", Message: "Course run updated."})
		http.Redirect(w, r, courseRunListURL(slug), http.StatusFound)
	}
}

// saveRunForm validates the create/edit form and persists the run.
// On a rejected submission it flashes the message and redirects back to the
// form page, returning false; the run is created or updated only when every
// rule passes, in which case it returns true.
func saveRunForm(db *sql.DB, w http.ResponseWriter, r *http.Request, course *models.Course, runID int64, backURL string) bool {
	if err := r.ParseForm(); err != nil {
		http.Error(w, "bad request", http.StatusBadRequest)
		return false
	}

	title := strings.TrimSpace(r.FormValue("title"))
	semester := strings.TrimSpace(r.FormValue("semester"))
	studyProgram := strings.TrimSpace(r.FormValue("study_program"))
	courseLevel := strings.TrimSpace(r.FormValue("course_level"))
	status := strings.ToLower(strings.TrimSpace(r.FormValue("status")))
	startDate := strings.TrimSpace(r.FormValue("start_date"))
	endDate := strings.TrimSpace(r.FormValue("end_date"))
	weeks, _ := strconv.Atoi(r.FormValue("weeks"))
	if weeks <= 0 {
		weeks = 12
	}
	excluded := parseExcludedWeeks(r.FormValue("excluded_weeks"))
	testDateCount, _ := strconv.Atoi(r.FormValue("test_date_count"))
	if testDateCount < 0 {
		testDateCount = 0
	}

	var instructorID any
	if idStr := strings.TrimSpace(r.FormValue("instructor")); idStr != "" {
		if id, err := strconv.ParseInt(idStr, 10, 64); err == nil {
			instructorID = id
		}
	}

	statusUpper, ok := map[string]string{
		"active":    models.RunStatusActive,
		"completed": models.RunStatusCompleted,
		"demo":      models.RunStatusDemo,
	}[status]
	if !ok {
		statusUpper = ""
	}

	if title == "" {
		flashAndBack(w, r, "Title is required.", backURL)
		return false
	}
	if statusUpper == "" {
		flashAndBack(w, r, "Status must be one of Active, Completed or Demo.", backURL)
		return false
	}
	// The semester format rule applies to every status except Demo, and to a
	// semester that is actually supplied: a run may have no semester at all
	// (it stays unset), and a Demo run may carry any value.
	if status != "demo" && semester != "" && !semesterRe.MatchString(semester) {
		flashAndBack(w, r, "Semester must look like 2026-WS or 2026-SS.", backURL)
		return false
	}
	if _, err := time.Parse("2006-01-02", startDate); err != nil {
		flashAndBack(w, r, "Start date is required.", backURL)
		return false
	}
	if _, err := time.Parse("2006-01-02", endDate); err != nil {
		flashAndBack(w, r, "End date is required.", backURL)
		return false
	}

	excludedJSON, _ := json.Marshal(models.ExcludedWeeks(excluded))

	if runID == 0 {
		_, err := db.Exec(`
			INSERT INTO course_runs (course_id, title, semester, study_program, course_level,
				instructor_id, status, start_date, end_date, weeks, excluded_weeks, test_date_count)
			VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
			course.ID, title, semester, studyProgram, courseLevel, instructorID,
			statusUpper, startDate, endDate, weeks, string(excludedJSON), testDateCount)
		if err != nil {
			flashAndBack(w, r, "Could not create course run.", backURL)
			return false
		}
	} else {
		_, err := db.Exec(`
			UPDATE course_runs SET
				title = ?, semester = ?, study_program = ?, course_level = ?, instructor_id = ?,
				status = ?, start_date = ?, end_date = ?, weeks = ?, excluded_weeks = ?, test_date_count = ?
			WHERE id = ? AND course_id = ?`,
			title, semester, studyProgram, courseLevel, instructorID,
			statusUpper, startDate, endDate, weeks, string(excludedJSON), testDateCount,
			runID, course.ID)
		if err != nil {
			flashAndBack(w, r, "Could not update course run.", backURL)
			return false
		}
	}
	return true
}

// CourseRunTestDates is the run's own test-dates page: it lists the run's test
// dates with per-date actions and offers the test-date generation form.
func CourseRunTestDates(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireCourseAccess(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadCourseRun(db, course.ID, runID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		tdRows, err := db.Query(`
			SELECT id, course_run_id, scheduled_at, registration_deadline
			FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, run.ID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer tdRows.Close()

		type TestDateItem struct {
			TestDate          models.TestDate
			RegistrationCount int
		}
		var testDates []TestDateItem
		for tdRows.Next() {
			var item TestDateItem
			if err := tdRows.Scan(&item.TestDate.ID, &item.TestDate.CourseRunID, &item.TestDate.ScheduledAt, &item.TestDate.RegistrationDeadline); err != nil {
				continue
			}
			db.QueryRow(`SELECT COUNT(*) FROM test_registrations WHERE test_date_id = ?`, item.TestDate.ID).Scan(&item.RegistrationCount)
			testDates = append(testDates, item)
		}

		tmpl.Render(w, "courses/course_run_test_dates.html", PageData{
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

// CourseRunSchedule shows the week grid for a course run.
func CourseRunSchedule(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireCourseAccess(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadCourseRun(db, course.ID, runID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Load test dates
		tdRows, _ := db.Query(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at ASC`, runID)
		var testDates []models.TestDate
		if tdRows != nil {
			for tdRows.Next() {
				var td models.TestDate
				tdRows.Scan(&td.ID, &td.CourseRunID, &td.ScheduledAt, &td.RegistrationDeadline)
				testDates = append(testDates, td)
			}
			tdRows.Close()
		}

		weeks, err := services.BuildCourseRunSchedule(*run, testDates)
		if err != nil {
			http.Error(w, "schedule error", http.StatusInternalServerError)
			return
		}

		tmpl.Render(w, "courses/course_run_schedule.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":   run,
				"Weeks": weeks,
			},
		})
	}
}

// CreateTestDatesForm shows the test date creation form.
func CreateTestDatesForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireCourseAccess(w, r, db, slug)
		if course == nil {
			return
		}

		var run models.CourseRun
		err := db.QueryRow(`SELECT id, course_id, title, start_date, test_date_count FROM course_runs WHERE id = ? AND course_id = ?`,
			runID, course.ID).Scan(&run.ID, &run.CourseID, &run.Title, &run.StartDate, &run.TestDateCount)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Existing test dates
		tdRows, _ := db.Query(`SELECT id, scheduled_at, registration_deadline FROM test_dates WHERE course_run_id = ? ORDER BY scheduled_at`, runID)
		var existing []models.TestDate
		if tdRows != nil {
			for tdRows.Next() {
				var td models.TestDate
				tdRows.Scan(&td.ID, &td.ScheduledAt, &td.RegistrationDeadline)
				existing = append(existing, td)
			}
			tdRows.Close()
		}

		tmpl.Render(w, "courses/create_test_dates.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"Run":           run,
				"ExistingDates": existing,
			},
		})
	}
}

// CreateTestDatesPost saves new test dates.
func CreateTestDatesPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, _ := requireCourseAccess(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		var run models.CourseRun
		err := db.QueryRow(`SELECT id, course_id, test_date_count FROM course_runs WHERE id = ? AND course_id = ?`,
			runID, course.ID).Scan(&run.ID, &run.CourseID, &run.TestDateCount)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		testDatesURL := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/testdates"
		firstDateStr := r.FormValue("first_date")
		firstTimeStr := r.FormValue("first_time")
		intervalWeeksStr := r.FormValue("interval")
		numberOfTestsStr := r.FormValue("number_of_tests")
		skipDatesStr := r.FormValue("skip_dates") // comma-separated dates
		removeExisting := r.FormValue("remove_existing") == "1"

		if firstDateStr == "" || firstTimeStr == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "First date and time are required."})
			http.Redirect(w, r, testDatesURL, http.StatusFound)
			return
		}

		intervalWeeks, _ := strconv.Atoi(intervalWeeksStr)
		if intervalWeeks < 1 {
			intervalWeeks = 1
		}

		if numberOfTests, err := strconv.Atoi(numberOfTestsStr); err == nil && numberOfTests > 0 {
			run.TestDateCount = numberOfTests
		}

		berlin, _ := time.LoadLocation("Europe/Berlin")
		firstDateTime, err := time.ParseInLocation("2006-01-02 15:04", firstDateStr+" "+firstTimeStr, berlin)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid date/time format."})
			http.Redirect(w, r, testDatesURL, http.StatusFound)
			return
		}

		// Parse skip dates
		skipSet := make(map[string]bool)
		if skipDatesStr != "" {
			for _, d := range splitComma(skipDatesStr) {
				skipSet[d] = true
			}
		}

		if removeExisting {
			// Delete test dates with no registrations
			db.Exec(`
				DELETE FROM test_dates WHERE course_run_id = ? AND id NOT IN (
					SELECT test_date_id FROM test_registrations
				)`, runID)
		}

		// Generate dates
		count := run.TestDateCount
		generated := 0
		current := firstDateTime
		for generated < count {
			dateKey := current.Format("2006-01-02")
			if !skipSet[dateKey] {
				// registration_deadline = midnight (00:00) the day before in Berlin
				deadline := time.Date(current.Year(), current.Month(), current.Day(), 0, 0, 0, 0, berlin)
				deadline = deadline.AddDate(0, 0, -1)

				db.Exec(`INSERT INTO test_dates (course_run_id, scheduled_at, registration_deadline) VALUES (?, ?, ?)`,
					runID, current, deadline)
				generated++
			}
			current = current.AddDate(0, 0, intervalWeeks*7)
		}

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Created %d test dates.", generated)})
		http.Redirect(w, r, testDatesURL, http.StatusFound)
	}
}

func splitComma(s string) []string {
	var result []string
	for _, part := range splitBy(s, ',') {
		if trimmed := trimSpace(part); trimmed != "" {
			result = append(result, trimmed)
		}
	}
	return result
}

func splitBy(s string, sep rune) []string {
	var parts []string
	start := 0
	for i, c := range s {
		if c == sep {
			parts = append(parts, s[start:i])
			start = i + 1
		}
	}
	parts = append(parts, s[start:])
	return parts
}

func trimSpace(s string) string {
	start, end := 0, len(s)
	for start < end && (s[start] == ' ' || s[start] == '\t' || s[start] == '\n' || s[start] == '\r') {
		start++
	}
	for end > start && (s[end-1] == ' ' || s[end-1] == '\t' || s[end-1] == '\n' || s[end-1] == '\r') {
		end--
	}
	return s[start:end]
}

// ExportTestDateCSV exports test registrations for a test date as CSV.
func ExportTestDateCSV(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		testDateIDStr := r.PathValue("id")
		testDateID, _ := strconv.ParseInt(testDateIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		// Verify test date belongs to this course
		var runCourseID int64
		err := db.QueryRow(`
			SELECT cr.course_id FROM test_dates td
			JOIN course_runs cr ON cr.id = td.course_run_id
			WHERE td.id = ?`, testDateID).Scan(&runCourseID)
		if err != nil || runCourseID != course.ID {
			http.NotFound(w, r)
			return
		}

		rows, err := db.Query(`
			SELECT u.email, u.first_name, u.last_name, t.title, t.running_number,
			       tr.registered_at,
			       res.attended, res.percentage, res.passed, res.notes
			FROM test_registrations tr
			JOIN users u ON u.id = tr.user_id
			JOIN tests t ON t.id = tr.test_id
			LEFT JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.test_date_id = ?
			ORDER BY u.last_name, u.first_name`, testDateID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		w.Header().Set("Content-Type", "text/csv")
		w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="test_date_%d.csv"`, testDateID))
		cw := csv.NewWriter(w)
		cw.Write([]string{"Email", "First Name", "Last Name", "Test", "Test #", "Registered At", "Attended", "Percentage", "Passed", "Notes"})

		for rows.Next() {
			var email, firstName, lastName, testTitle string
			var testNum int
			var registeredAt time.Time
			var attended sql.NullInt64
			var percentage sql.NullFloat64
			var passed sql.NullInt64
			var notes sql.NullString
			rows.Scan(&email, &firstName, &lastName, &testTitle, &testNum,
				&registeredAt, &attended, &percentage, &passed, &notes)

			cw.Write([]string{
				email, firstName, lastName, testTitle, strconv.Itoa(testNum),
				registeredAt.Format("2006-01-02 15:04"),
				nullIntToStr(attended), nullFloatToPct(percentage),
				nullIntToBool(passed), notes.String,
			})
		}
		cw.Flush()
	}
}

// TestOption is a test offered in a select on the record-results page: id and
// title (everywhere a test is offered or shown, it is identified by its title).
type TestOption struct {
	ID    int64
	Title string
}

// nextUnpassedTestID returns the participant's next not-yet-passed test: the
// lowest-numbered test of the course for which they have no recorded passing
// result (attended and graded as passed). A test that was failed, missed or
// merely registered-for does not count as passed. The second return value is
// false when the participant has no such test (they passed every test).
func nextUnpassedTestID(db *sql.DB, courseID, userID int64) (int64, bool) {
	var id int64
	err := db.QueryRow(`
		SELECT t.id FROM tests t
		WHERE t.course_id = ?
		  AND NOT EXISTS (SELECT 1 FROM test_registrations tr
		                 JOIN test_results res ON res.test_registration_id = tr.id
		                 WHERE tr.user_id = ? AND tr.test_id = t.id
		                   AND res.passed = 1 AND res.attended = 1)
		ORDER BY t.running_number ASC`, courseID, userID).Scan(&id)
	if err != nil {
		return 0, false
	}
	return id, true
}

// courseTestOptions loads every test of the course, in running-number order.
func courseTestOptions(db *sql.DB, courseID int64) []TestOption {
	rows, err := db.Query(`
		SELECT id, title FROM tests
		WHERE course_id = ?
		ORDER BY running_number ASC, id ASC`, courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var options []TestOption
	for rows.Next() {
		var o TestOption
		if err := rows.Scan(&o.ID, &o.Title); err != nil {
			return nil
		}
		options = append(options, o)
	}
	return options
}

// participantOption is a course participant offered in the add-participant
// control: shown by username, with their next not-yet-passed test (0 when they
// have passed every test).
type participantOption struct {
	ID       int64
	Username string
	NextTest int64
}

// courseParticipants loads the course's participants in name then username
// order, each with their next not-yet-passed test.
func courseParticipants(db *sql.DB, courseID int64) []participantOption {
	rows, err := db.Query(`
		SELECT u.id, u.username
		FROM course_users cu
		JOIN users u ON u.id = cu.user_id
		WHERE cu.course_id = ? AND cu.is_participant = 1
		ORDER BY u.last_name ASC, u.first_name ASC, u.username ASC`, courseID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var participants []participantOption
	for rows.Next() {
		var p participantOption
		if err := rows.Scan(&p.ID, &p.Username); err != nil {
			return nil
		}
		if next, ok := nextUnpassedTestID(db, courseID, p.ID); ok {
			p.NextTest = next
		}
		participants = append(participants, p)
	}
	return participants
}

// testDateBelongsToCourse reports whether the test date belongs to a run of
// the given course.
func testDateBelongsToCourse(db *sql.DB, courseID, testDateID int64) bool {
	var runCourseID int64
	err := db.QueryRow(`
		SELECT cr.course_id FROM test_dates td
		JOIN course_runs cr ON cr.id = td.course_run_id
		WHERE td.id = ?`, testDateID).Scan(&runCourseID)
	return err == nil && runCourseID == courseID
}

// testDateResultsURL is the record-results page for a test date.
func testDateResultsURL(slug string, testDateID int64) string {
	return "/courses/" + slug + "/instructor/test-dates/" + strconv.FormatInt(testDateID, 10) + "/results/"
}

// RecordTestResultsForm shows the results recording form.
func RecordTestResultsForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		testDateIDStr := r.PathValue("id")
		testDateID, _ := strconv.ParseInt(testDateIDStr, 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		var td models.TestDate
		err := db.QueryRow(`SELECT id, course_run_id, scheduled_at, registration_deadline FROM test_dates WHERE id = ?`, testDateID).
			Scan(&td.ID, &td.CourseRunID, &td.ScheduledAt, &td.RegistrationDeadline)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		// Verify belongs to course
		var runCourseID int64
		db.QueryRow(`SELECT course_id FROM course_runs WHERE id = ?`, td.CourseRunID).Scan(&runCourseID)
		if runCourseID != course.ID {
			http.NotFound(w, r)
			return
		}

		type RegistrationRow struct {
			Reg      models.TestRegistration
			User     models.User
			Test     models.Test
			Result   *models.TestResult
			NextTest int64 // participant's next not-yet-passed test, 0 when none
		}

		rows, err := db.Query(`
			SELECT tr.id, tr.user_id, tr.test_id, tr.test_date_id,
			       u.username, u.email, u.first_name, u.last_name,
			       t.id, t.running_number, t.title,
			       res.id, res.attended, res.percentage, res.passed, res.notes
			FROM test_registrations tr
			JOIN users u ON u.id = tr.user_id
			JOIN tests t ON t.id = tr.test_id
			LEFT JOIN test_results res ON res.test_registration_id = tr.id
			WHERE tr.test_date_id = ?
			ORDER BY t.running_number, u.last_name, u.first_name, u.username`, testDateID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var registrations []RegistrationRow
		for rows.Next() {
			var row RegistrationRow
			var resID, resAttended, resPassed sql.NullInt64
			var resPercentage sql.NullFloat64
			var resNotes sql.NullString
			rows.Scan(
				&row.Reg.ID, &row.Reg.UserID, &row.Reg.TestID, &row.Reg.TestDateID,
				&row.User.Username, &row.User.Email, &row.User.FirstName, &row.User.LastName,
				&row.Test.ID, &row.Test.RunningNumber, &row.Test.Title,
				&resID, &resAttended, &resPercentage, &resPassed, &resNotes,
			)
			if resID.Valid {
				res := &models.TestResult{
					ID:                 resID.Int64,
					TestRegistrationID: row.Reg.ID,
					Attended:           resAttended.Int64 == 1,
					Notes:              resNotes.String,
				}
				if resPercentage.Valid {
					pct := resPercentage.Float64
					res.Percentage = &pct
				}
				if resPassed.Valid {
					passed := resPassed.Int64 == 1
					res.Passed = &passed
				}
				row.Result = res
			}
			if next, ok := nextUnpassedTestID(db, course.ID, row.Reg.UserID); ok {
				row.NextTest = next
			}
			registrations = append(registrations, row)
		}

		participants := courseParticipants(db, course.ID)
		var firstNextTest int64
		if len(participants) > 0 {
			firstNextTest = participants[0].NextTest
		}

		tmpl.Render(w, "courses/record_test_results.html", PageData{
			User:       user,
			Course:     course,
			CourseUser: cu,
			Flash:      flash,
			ActiveTab:  "instructor",
			Data: map[string]any{
				"TestDate":       td,
				"Registrations":  registrations,
				"Tests":          courseTestOptions(db, course.ID),
				"Participants":   participants,
				"FirstNextTest":  firstNextTest,
			},
		})
	}
}

// RecordTestResultsPost saves test results.
func RecordTestResultsPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		testDateIDStr := r.PathValue("id")
		testDateID, _ := strconv.ParseInt(testDateIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		// Verify test date belongs to course
		var runCourseID int64
		err := db.QueryRow(`SELECT cr.course_id FROM test_dates td JOIN course_runs cr ON cr.id = td.course_run_id WHERE td.id = ?`, testDateID).Scan(&runCourseID)
		if err != nil || runCourseID != course.ID {
			http.NotFound(w, r)
			return
		}

		// Parse form: reg_ID_attended, reg_ID_percentage, reg_ID_passed, reg_ID_notes
		// Get all registration IDs for this test date
		rows, err := db.Query(`SELECT id FROM test_registrations WHERE test_date_id = ?`, testDateID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var regIDs []int64
		for rows.Next() {
			var id int64
			rows.Scan(&id)
			regIDs = append(regIDs, id)
		}

		var problems []string
		for _, regID := range regIDs {
			key := strconv.FormatInt(regID, 10)
			attended := r.FormValue("attended_"+key) == "1"
			pctStr := strings.TrimSpace(r.FormValue("percentage_"+key))
			passedStr := r.FormValue("passed_"+key)
			notes := r.FormValue("notes_"+key)

			// Scores are stored as a 0-100 percentage. Reject anything else
			// rather than silently accepting it.
			var percentage *float64
			pctRejected := false
			if pctStr != "" {
				p, parseErr := strconv.ParseFloat(pctStr, 64)
				switch {
				case parseErr != nil:
					pctRejected = true
					problems = append(problems, fmt.Sprintf("score %q is not a number", pctStr))
				case p < 0 || p > 100:
					pctRejected = true
					problems = append(problems, fmt.Sprintf("%s is outside the 0-100 range", pctStr))
				default:
					percentage = &p
				}
			}
			var passed *bool
			if passedStr == "1" {
				t := true
				passed = &t
			} else if passedStr == "0" {
				f := false
				passed = &f
			}

			if pctRejected {
				// Keep the previously recorded percentage unchanged.
				var exists int
				if err := db.QueryRow(`SELECT COUNT(*) FROM test_results WHERE test_registration_id = ?`, regID).Scan(&exists); err == nil && exists > 0 {
					_, err = db.Exec(`
						UPDATE test_results SET
							attended = ?,
							passed = ?,
							notes = ?,
							recorded_at = CURRENT_TIMESTAMP,
							recorded_by_id = ?
						WHERE test_registration_id = ?`,
						boolToInt(attended), passed, notes, user.ID, regID)
				}
				continue
			}

			_, err = db.Exec(`
				INSERT INTO test_results (test_registration_id, attended, percentage, passed, notes, recorded_by_id)
				VALUES (?, ?, ?, ?, ?, ?)
				ON CONFLICT(test_registration_id) DO UPDATE SET
					attended = excluded.attended,
					percentage = excluded.percentage,
					passed = excluded.passed,
					notes = excluded.notes,
					recorded_at = CURRENT_TIMESTAMP,
					recorded_by_id = excluded.recorded_by_id`,
				regID, boolToInt(attended), percentage, passed, notes, user.ID)
			if err != nil {
				// Log but continue
				_ = err
			}
		}

		if len(problems) > 0 {
			SetFlash(w, FlashMessage{Type: "error",
				Message: "Some scores were not saved: " + strings.Join(problems, "; ") + ". Scores must be a percentage between 0 and 100."})
		} else {
			SetFlash(w, FlashMessage{Type: "success", Message: "Results saved."})
		}
		http.Redirect(w, r, "/courses/"+slug+"/instructor/test-dates/"+testDateIDStr+"/results/", http.StatusFound)
	}
}

// RegisterTestDateParticipant registers a participant of the course for a
// test on the page's test date (a walk-in). It creates no result: the new
// registration has no attendance, score or pass/fail until the instructor
// records one. It is not bound by the registration deadline — the record is
// corrected on exam day and afterwards alike.
func RegisterTestDateParticipant(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		testDateID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		backURL := testDateResultsURL(slug, testDateID)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		if !testDateBelongsToCourse(db, course.ID, testDateID) {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		userID, _ := strconv.ParseInt(r.FormValue("user_id"), 10, 64)
		testID, _ := strconv.ParseInt(r.FormValue("test"), 10, 64)

		// The chosen participant must be a participant of the course.
		var username string
		err := db.QueryRow(`
			SELECT u.username FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.is_participant = 1 AND cu.user_id = ?`,
			course.ID, userID).Scan(&username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, backURL, http.StatusFound)
			return
		}

		// An unchosen test defaults to the participant's next not-yet-passed test.
		if testID == 0 {
			var ok bool
			testID, ok = nextUnpassedTestID(db, course.ID, userID)
			if !ok {
				SetFlash(w, FlashMessage{Type: "error",
					Message: fmt.Sprintf("%s has passed every test — choose a test to register them for.", username)})
				http.Redirect(w, r, backURL, http.StatusFound)
				return
			}
		}

		var testTitle string
		err = db.QueryRow(`SELECT title FROM tests WHERE id = ? AND course_id = ?`, testID, course.ID).Scan(&testTitle)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid test."})
			http.Redirect(w, r, backURL, http.StatusFound)
			return
		}

		// A participant cannot be registered twice for the same test on the same
		// date: refuse and change nothing.
		var dup int
		db.QueryRow(`
			SELECT COUNT(*) FROM test_registrations
			WHERE user_id = ? AND test_id = ? AND test_date_id = ?`,
			userID, testID, testDateID).Scan(&dup)
		if dup > 0 {
			SetFlash(w, FlashMessage{Type: "error",
				Message: fmt.Sprintf("%s is already registered for %s on this date.", username, testTitle)})
			http.Redirect(w, r, backURL, http.StatusFound)
			return
		}

		if _, err := db.Exec(`
			INSERT INTO test_registrations (user_id, test_id, test_date_id)
			VALUES (?, ?, ?)`, userID, testID, testDateID); err != nil {
			SetFlash(w, FlashMessage{Type: "error",
				Message: fmt.Sprintf("%s is already registered for %s on this date.", username, testTitle)})
			http.Redirect(w, r, backURL, http.StatusFound)
			return
		}

		SetFlash(w, FlashMessage{Type: "success",
			Message: fmt.Sprintf("Registered %s for %s.", username, testTitle)})
		http.Redirect(w, r, backURL, http.StatusFound)
	}
}

// ChangeRegistrationTest changes which test an existing registration on the
// page's test date is for. The registration stays on the same test date, and
// any already-recorded result (score, pass/fail, attendance, note) stays with
// it — only the test pointer moves.
func ChangeRegistrationTest(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		testDateID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		regID, _ := strconv.ParseInt(r.PathValue("registrationID"), 10, 64)
		backURL := testDateResultsURL(slug, testDateID)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}
		if !testDateBelongsToCourse(db, course.ID, testDateID) {
			http.NotFound(w, r)
			return
		}

		// The registration must belong to this test date.
		var userID, currentTestID int64
		var username string
		err := db.QueryRow(`
			SELECT tr.user_id, tr.test_id, u.username
			FROM test_registrations tr
			JOIN users u ON u.id = tr.user_id
			WHERE tr.id = ? AND tr.test_date_id = ?`, regID, testDateID).
			Scan(&userID, &currentTestID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Registration not found."})
			http.Redirect(w, r, backURL, http.StatusFound)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		targetTestID, _ := strconv.ParseInt(r.FormValue("test"), 10, 64)

		// An unchosen test defaults to the participant's next not-yet-passed test.
		if targetTestID == 0 {
			var ok bool
			targetTestID, ok = nextUnpassedTestID(db, course.ID, userID)
			if !ok {
				SetFlash(w, FlashMessage{Type: "error",
					Message: fmt.Sprintf("%s has passed every test — choose a test to move the registration to.", username)})
				http.Redirect(w, r, backURL, http.StatusFound)
				return
			}
		}

		var testTitle string
		err = db.QueryRow(`SELECT title FROM tests WHERE id = ? AND course_id = ?`, targetTestID, course.ID).Scan(&testTitle)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid test."})
			http.Redirect(w, r, backURL, http.StatusFound)
			return
		}

		if targetTestID != currentTestID {
			// A participant cannot be registered twice for the same test on the
			// same date: refuse and change nothing.
			var dup int
			db.QueryRow(`
				SELECT COUNT(*) FROM test_registrations
				WHERE user_id = ? AND test_id = ? AND test_date_id = ? AND id != ?`,
				userID, targetTestID, testDateID, regID).Scan(&dup)
			if dup > 0 {
				SetFlash(w, FlashMessage{Type: "error",
					Message: fmt.Sprintf("%s is already registered for %s on this date.", username, testTitle)})
				http.Redirect(w, r, backURL, http.StatusFound)
				return
			}

			if _, err := db.Exec(`UPDATE test_registrations SET test_id = ? WHERE id = ?`,
				targetTestID, regID); err != nil {
				SetFlash(w, FlashMessage{Type: "error",
					Message: fmt.Sprintf("%s is already registered for %s on this date.", username, testTitle)})
				http.Redirect(w, r, backURL, http.StatusFound)
				return
			}
		}

		SetFlash(w, FlashMessage{Type: "success",
			Message: fmt.Sprintf("Moved %s to %s.", username, testTitle)})
		http.Redirect(w, r, backURL, http.StatusFound)
	}
}

// FormatPct renders a stored percentage for display: integral values get
// one decimal (75 -> "75.0"), others are rounded to two (71.666… -> "71.67").
func FormatPct(p float64) string {
	if p == math.Trunc(p) {
		return strconv.FormatFloat(p, 'f', 1, 64)
	}
	return strconv.FormatFloat(math.Round(p*100)/100, 'f', -1, 64)
}

func nullFloatToPct(n sql.NullFloat64) string {
	if !n.Valid {
		return ""
	}
	return FormatPct(n.Float64)
}

func nullIntToStr(n sql.NullInt64) string {
	if !n.Valid {
		return ""
	}
	return strconv.FormatInt(n.Int64, 10)
}

func nullIntToBool(n sql.NullInt64) string {
	if !n.Valid {
		return ""
	}
	if n.Int64 == 1 {
		return "Yes"
	}
	return "No"
}

func boolToInt(b bool) int {
	if b {
		return 1
	}
	return 0
}
