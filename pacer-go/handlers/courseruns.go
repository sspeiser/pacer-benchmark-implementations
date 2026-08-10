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

// loadInstructorRuns returns every Active course run of the course that the
// given user is the assigned instructor of, ordered by start date. These are
// the runs offered as direct entries in the instructor menu.
func loadInstructorRuns(db *sql.DB, courseID, instructorID int64) ([]models.CourseRun, error) {
	rows, err := db.Query(`
		SELECT cr.id, cr.course_id, cr.title, cr.semester, cr.study_program, cr.course_level,
		       cr.instructor_id, u.username, cr.status, cr.start_date, cr.end_date, cr.weeks,
		       cr.excluded_weeks, cr.test_date_count, cr.enrollment_open
		FROM course_runs cr
		LEFT JOIN users u ON u.id = cr.instructor_id
		WHERE cr.course_id = ? AND cr.instructor_id = ? AND cr.status = 'active'
		ORDER BY cr.start_date ASC, cr.id ASC`, courseID, instructorID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	var runs []models.CourseRun
	for rows.Next() {
		var run models.CourseRun
		var excludedJSON string
		var semester, studyProgram, courseLevel sql.NullString
		var instructorIDNull sql.NullInt64
		var username sql.NullString
		if err := rows.Scan(
			&run.ID, &run.CourseID, &run.Title, &semester, &studyProgram, &courseLevel,
			&instructorIDNull, &username, &run.Status, &run.StartDate, &run.EndDate,
			&run.Weeks, &excludedJSON, &run.TestDateCount, &run.EnrollmentOpen,
		); err != nil {
			continue
		}
		run.Semester = semester.String
		run.StudyProgram = studyProgram.String
		run.CourseLevel = courseLevel.String
		if instructorIDNull.Valid {
			id := instructorIDNull.Int64
			run.InstructorID = &id
			if username.Valid {
				run.Instructor = &models.User{ID: id, Username: username.String}
			}
		}
		_ = json.Unmarshal([]byte(excludedJSON), &run.ExcludedWeeks)
		runs = append(runs, run)
	}
	return runs, rows.Err()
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

// CourseRunCreateForm shows the create course run form.
func CourseRunCreateForm(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		instructors, err := loadInstructorCandidates(db, course.ID, nil)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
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
				"FormAction":  "/courses/" + slug + "/instructor/courseruns/new",
			},
		})
	}
}

// CourseRunCreatePost creates a course run from the create form.
func CourseRunCreatePost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")

		course, _ := requireInstructor(w, r, db, slug)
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

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadRunForCourse(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		instructors, err := loadInstructorCandidates(db, course.ID, run.InstructorID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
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

		course, _ := requireInstructor(w, r, db, slug)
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

// RunParticipantRow is one row of a course run's overview table: a single
// enrolled participant with their progress figures, scoped to the run.
type RunParticipantRow struct {
	User       models.User
	Pace       string
	UnitsDone  int
	TotalUnits int
	TestsDone  int
	TotalTests int
	Failed     int
	NextUnit   *models.Unit
	NextTest   *models.Test
	Status     string
}

// CourseRunOverview shows the run's own overview: exactly the participants
// enrolled in this run, each with their progress figures, plus links onward
// to the run's schedule, test dates and enrollments.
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

		rows, err := db.Query(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name, cu2.pace
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			LEFT JOIN course_users cu2 ON cu2.user_id = u.id AND cu2.course_id = ?
			WHERE cre.course_run_id = ?
			ORDER BY u.last_name ASC, u.first_name ASC, u.username ASC`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		defer rows.Close()

		var totalUnits int
		db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&totalUnits)
		var totalTests int
		db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id = ?`, course.ID).Scan(&totalTests)

		pc := services.NewProgressCalculator(db, *course)
		var participants []RunParticipantRow
		for rows.Next() {
			var p RunParticipantRow
			var pace sql.NullString
			if err := rows.Scan(&p.User.ID, &p.User.Email, &p.User.Username, &p.User.FirstName, &p.User.LastName, &pace); err != nil {
				continue
			}
			p.Pace = pace.String
			if p.Pace == "" {
				p.Pace = "normal"
			}
			p.TotalUnits = totalUnits
			p.TotalTests = totalTests

			units, _ := pc.ComputeUnitsWithStatus(p.User.ID, p.Pace)
			tests, _ := pc.ComputeTestsWithStatus(p.User.ID, p.Pace)
			for _, u := range units {
				if u.Status == services.StatusCompleted || u.Status == services.StatusCompletedLate {
					p.UnitsDone++
				} else if p.NextUnit == nil {
					nu := u.Unit
					p.NextUnit = &nu
				}
			}
			for _, t := range tests {
				passed := t.Status == services.StatusPassedOnTime || t.Status == services.StatusPassedLate
				if passed {
					p.TestsDone++
				}
				if t.Status == services.StatusFailed {
					p.Failed++
				}
				if p.NextTest == nil && !passed {
					nt := t.Test
					p.NextTest = &nt
				}
			}
			p.Status, _ = pc.ParticipantStatus(p.User.ID, p.Pace)
			participants = append(participants, p)
		}
		rows.Close()

		// CSV export of the same table.
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="course_run_%d_participants.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Email", "Name", "Pace", "Units Done", "Total Units", "Tests Passed", "Total Tests", "Failed", "Next Unit", "Next Test", "Status"})
			for _, p := range participants {
				nextUnit := ""
				if p.NextUnit != nil {
					nextUnit = fmt.Sprintf("%d - %s", p.NextUnit.RunningNumber, p.NextUnit.Title)
				}
				nextTest := ""
				if p.NextTest != nil {
					nextTest = fmt.Sprintf("%d - %s", p.NextTest.RunningNumber, p.NextTest.Title)
				}
				cw.Write([]string{
					p.User.Email,
					strings.TrimSpace(p.User.FirstName + " " + p.User.LastName),
					p.Pace,
					strconv.Itoa(p.UnitsDone),
					strconv.Itoa(p.TotalUnits),
					strconv.Itoa(p.TestsDone),
					strconv.Itoa(p.TotalTests),
					strconv.Itoa(p.Failed),
					nextUnit,
					nextTest,
					p.Status,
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
			},
		})
	}
}

// CourseRunEnrollments shows the run's enrollments page: the participants
// enrolled in this run, each with a remove action, plus a select of course
// participants not yet in the run to enroll.
func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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

		type EnrolledRow struct {
			User       models.User
			Enrollment models.CourseRunEnrollment
		}
		rows, err := db.Query(`
			SELECT u.id, u.email, u.username, u.first_name, u.last_name, cre.id, cre.sequence
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.course_run_id = ?
			ORDER BY u.last_name ASC, u.first_name ASC, u.username ASC`, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var enrolled []EnrolledRow
		for rows.Next() {
			var e EnrolledRow
			if err := rows.Scan(&e.User.ID, &e.User.Email, &e.User.Username, &e.User.FirstName, &e.User.LastName,
				&e.Enrollment.ID, &e.Enrollment.Sequence); err != nil {
				continue
			}
			enrolled = append(enrolled, e)
		}
		rows.Close()

		type Candidate struct {
			CourseUserID int64
			UserID       int64
			Username     string
			Email        string
		}
		candRows, err := db.Query(`
			SELECT cu.id, u.id, u.username, u.email
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.course_id = ? AND cu.is_participant = 1
			  AND cu.user_id NOT IN (SELECT user_id FROM course_run_enrollments WHERE course_run_id = ?)
			ORDER BY u.username ASC`, course.ID, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}
		var candidates []Candidate
		for candRows.Next() {
			var c Candidate
			if err := candRows.Scan(&c.CourseUserID, &c.UserID, &c.Username, &c.Email); err != nil {
				continue
			}
			candidates = append(candidates, c)
		}
		candRows.Close()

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
			},
		})
	}
}

// CourseRunEnrollmentsPost handles the two mutations on the run's enrollments
// page: enrolling a course participant into the run, and removing one from it.
func CourseRunEnrollmentsPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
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

		redirect := "/courses/" + slug + "/instructor/courseruns/" + runIDStr + "/enrollments/"

		// Remove from run: a per-row form carrying remove_user_id.
		if removeUserIDStr := strings.TrimSpace(r.FormValue("remove_user_id")); removeUserIDStr != "" {
			removeUserID, _ := strconv.ParseInt(removeUserIDStr, 10, 64)
			var enrolled int
			db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`, runID, removeUserID).Scan(&enrolled)
			if enrolled == 0 {
				SetFlash(w, FlashMessage{Type: "error", Message: "Participant is not enrolled in this run."})
				http.Redirect(w, r, redirect, http.StatusFound)
				return
			}
			username := participantUsername(db, removeUserID)
			if _, err := db.Exec(`DELETE FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`, runID, removeUserID); err != nil {
				SetFlash(w, FlashMessage{Type: "error", Message: "Could not remove participant from this run."})
			} else {
				SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, run.Title)})
			}
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}

		// Enroll: the enrollment form's course_user_id select.
		courseUserIDStr := strings.TrimSpace(r.FormValue("course_user_id"))
		if courseUserIDStr == "" {
			SetFlash(w, FlashMessage{Type: "error", Message: "No participant selected."})
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}
		courseUserID, _ := strconv.ParseInt(courseUserIDStr, 10, 64)
		var userID int64
		err = db.QueryRow(`SELECT user_id FROM course_users WHERE id = ? AND course_id = ?`, courseUserID, course.ID).Scan(&userID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid participant."})
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}

		var already int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`, runID, userID).Scan(&already)
		if already > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant is already enrolled in this run."})
			http.Redirect(w, r, redirect, http.StatusFound)
			return
		}

		// Sequence follows the user's existing enrollments across the course's runs.
		var seq int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id IN (SELECT id FROM course_runs WHERE course_id = ?)`, userID, course.ID).Scan(&seq)
		if _, err := db.Exec(`INSERT INTO course_run_enrollments (user_id, course_run_id, sequence) VALUES (?, ?, ?)`, userID, runID, seq+1); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll participant in this run."})
		} else {
			username := participantUsername(db, userID)
			SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, run.Title)})
		}
		http.Redirect(w, r, redirect, http.StatusFound)
	}
}

// participantUsername returns the username of a user, or a fallback when missing.
func participantUsername(db *sql.DB, userID int64) string {
	var username string
	if err := db.QueryRow(`SELECT username FROM users WHERE id = ?`, userID).Scan(&username); err != nil || username == "" {
		return "participant"
	}
	return username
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
