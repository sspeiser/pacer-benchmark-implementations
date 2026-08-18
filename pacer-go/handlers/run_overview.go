package handlers

import (
	"database/sql"
	"encoding/csv"
	"fmt"
	"net/http"
	"strconv"

	"pacer/models"
	"pacer/services"
)

// activeMenuRuns returns the course's Active runs for which userID is the
// assigned instructor, in id order.
func activeMenuRuns(db *sql.DB, courseID, userID int64) []models.CourseRun {
	rows, err := db.Query(`
		SELECT id, course_id, title FROM course_runs
		WHERE course_id = ? AND instructor_id = ? AND UPPER(status) = 'ACTIVE'
		ORDER BY id`, courseID, userID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var runs []models.CourseRun
	for rows.Next() {
		var run models.CourseRun
		if err := rows.Scan(&run.ID, &run.CourseID, &run.Title); err != nil {
			continue
		}
		runs = append(runs, run)
	}
	return runs
}

// RunParticipant is one row of the run overview's participant table.
type RunParticipant struct {
	UserID      int64
	Username    string
	Name        string
	Email       string
	FirstName   string
	LastName    string
	UnitsDone   int
	UnitsTotal  int
	TestsDone   int
	TestsTotal  int
	Failed      int
	NextUnit    string
	NextTest    string
	Status      string // "On track", "Behind" or "At risk"
	StatusClass string // status-green / status-yellow / status-red
}

type RunParticipantList []RunParticipant

func (ls RunParticipantList) Len() int           { return len(ls) }
func (ls RunParticipantList) Swap(i, j int)      { ls[i], ls[j] = ls[j], ls[i] }
func (ls RunParticipantList) Less(i, j int) bool { return ls[i].Username < ls[j].Username }

// runParticipantRows builds the overview rows for the run's enrolled participants.
func runParticipantRows(db *sql.DB, course *models.Course, runID int64) (RunParticipantList, error) {
	var unitsTotal, testsTotal int
	db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id = ?`, course.ID).Scan(&unitsTotal)
	db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id = ?`, course.ID).Scan(&testsTotal)

	rows, err := db.Query(`
		SELECT cre.user_id, u.username, u.email, u.first_name, u.last_name,
		       COALESCE(cu.pace, 'normal')
		FROM course_run_enrollments cre
		JOIN users u ON u.id = cre.user_id
		LEFT JOIN course_users cu ON cu.user_id = u.id AND cu.course_id = ?
		WHERE cre.course_run_id = ?
		ORDER BY u.id ASC`, course.ID, runID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	pc := services.NewProgressCalculator(db, *course)
	var participants RunParticipantList
	for rows.Next() {
		var p RunParticipant
		var pace string
		if err := rows.Scan(&p.UserID, &p.Username, &p.Email, &p.FirstName, &p.LastName, &pace); err != nil {
			continue
		}

		if p.FirstName != "" || p.LastName != "" {
			p.Name = p.FirstName + " " + p.LastName
		} else {
			p.Name = p.Username
		}

		p.UnitsTotal = unitsTotal
		p.TestsTotal = testsTotal

		db.QueryRow(`
			SELECT COUNT(*) FROM unit_progress up
			JOIN units u ON u.id = up.unit_id
			WHERE up.user_id = ? AND u.course_id = ? AND up.finished_at IS NOT NULL`,
			p.UserID, course.ID).Scan(&p.UnitsDone)

		var unum, tnum int
		var utable, ttitle string
		if err := db.QueryRow(`
			SELECT u.running_number, u.title
			FROM units u
			WHERE u.course_id = ?
			  AND u.id NOT IN (
				SELECT up.unit_id FROM unit_progress up
				WHERE up.user_id = ? AND up.finished_at IS NOT NULL
		  )
			ORDER BY u.running_number ASC
			LIMIT 1`, course.ID, p.UserID).Scan(&unum, &utable); err == nil {
			p.NextUnit = fmt.Sprintf("%d. %s", unum, utable)
		}
		if err := db.QueryRow(`
			SELECT t.running_number, t.title
			FROM tests t
			WHERE t.course_id = ?
			  AND t.id NOT IN (
				SELECT tr.test_id FROM test_registrations tr
				JOIN test_results res ON res.test_registration_id = tr.id
				WHERE tr.user_id = ?
		  )
			ORDER BY t.running_number ASC
			LIMIT 1`, course.ID, p.UserID).Scan(&tnum, &ttitle); err == nil {
			p.NextTest = fmt.Sprintf("%d. %s", tnum, ttitle)
		}

		countTestResults(db, p.UserID, course.ID, &p.TestsDone, &p.Failed)

		key, err := pc.ParticipantStatus(p.UserID, pace)
		if err != nil {
			key = services.ParticipantGreen
		}
		switch key {
		case services.ParticipantYellow:
			p.Status, p.StatusClass = "Behind", "status-yellow"
		case services.ParticipantRed:
			p.Status, p.StatusClass = "At risk", "status-red"
		default:
			p.Status, p.StatusClass = "On track", "status-green"
		}

		participants = append(participants, p)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return participants, nil
}

// countTestResults counts the participant's passed tests and failed tests,
// considering only the most recent registration per test.
func countTestResults(db *sql.DB, userID, courseID int64, passed, failed *int) {
	regRows, err := db.Query(`
		SELECT tr.id, tr.test_id
		FROM test_registrations tr
		JOIN tests t ON t.id = tr.test_id
		WHERE tr.user_id = ? AND t.course_id = ?
		ORDER BY tr.registered_at DESC, tr.id DESC`, userID, courseID)
	if err != nil {
		return
	}
	defer regRows.Close()

	regByTest := make(map[int64]int64)
	var order []int64
	for regRows.Next() {
		var regID, testID int64
		if err := regRows.Scan(&regID, &testID); err != nil {
			continue
		}
		if _, seen := regByTest[testID]; !seen {
			regByTest[testID] = regID
			order = append(order, testID)
		}
	}
	for _, testID := range order {
		var passedVal sql.NullInt64
		scanErr := db.QueryRow(`SELECT passed FROM test_results WHERE test_registration_id = ?`,
			regByTest[testID]).Scan(&passedVal)
		if scanErr != nil {
			continue
		}
		if passedVal.Valid && passedVal.Int64 == 1 {
			*passed++
		} else {
			*failed++
		}
	}
}

// RunOverview shows a single course run's overview: its enrolled participants
// with progress figures, overall status, and links onward to the run's
// schedule, test dates and enrollments.
func RunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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

		participants, err := runParticipantRows(db, course, runID)
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="run_%d_participants.csv"`, runID))
			cw := csv.NewWriter(w)
			cw.Write([]string{"Email", "Username", "First Name", "Last Name",
				"Units Done", "Units Total", "Tests Done", "Tests Total", "Failed",
				"Next Unit", "Next Test", "Status"})
			for _, p := range participants {
				cw.Write([]string{
					p.Email, p.Username, p.FirstName, p.LastName,
					strconv.Itoa(p.UnitsDone), strconv.Itoa(p.UnitsTotal),
					strconv.Itoa(p.TestsDone), strconv.Itoa(p.TestsTotal), strconv.Itoa(p.Failed),
					p.NextUnit, p.NextTest, p.Status,
				})
			}
			cw.Flush()
			return
		}

		var instructorName string
		if run.InstructorID != nil {
			db.QueryRow(`SELECT username FROM users WHERE id = ?`, *run.InstructorID).Scan(&instructorName)
		}

		tmpl.Render(w, "courses/course_run_overview.html", PageData{
			User:           user,
			Course:         course,
			CourseUser:     cu,
			Flash:          flash,
			ActiveTab:      "instructor",
			InstructorRuns: activeMenuRuns(db, course.ID, user.ID),
			Data: map[string]any{
				"Run":            run,
				"InstructorName": instructorName,
				"Participants":   participants,
			},
		})
	}
}

// EnrollOption is one entry of the enrollments page's participant select.
type EnrollOption struct {
	CourseUserID int64
	Username     string
	Email        string
	Text         string // "<username> (<email>)"
}

// EnrolledItem is one row of the enrollments page's enrolled list.
type EnrolledItem struct {
	UserID   int64
	Name     string
	Username string
	Email    string
}

func enrolledItems(db *sql.DB, courseID, runID int64) []EnrolledItem {
	rows, err := db.Query(`
		SELECT u.id, u.username, u.email, u.first_name, u.last_name
		FROM course_run_enrollments cre
		JOIN users u ON u.id = cre.user_id
		WHERE cre.course_run_id = ?
		ORDER BY u.username ASC, u.id ASC`, runID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var items []EnrolledItem
	for rows.Next() {
		var item EnrolledItem
		var first, last string
		if err := rows.Scan(&item.UserID, &item.Username, &item.Email, &first, &last); err != nil {
			continue
		}
		if first != "" || last != "" {
			item.Name = first + " " + last
		} else {
			item.Name = item.Username
		}
		items = append(items, item)
	}
	return items
}

func enrollOptions(db *sql.DB, courseID, runID int64) []EnrollOption {
	rows, err := db.Query(`
		SELECT cu.id, u.username, u.email
		FROM course_users cu
		JOIN users u ON u.id = cu.user_id
		WHERE cu.course_id = ? AND cu.is_participant = 1
		  AND u.id NOT IN (
			SELECT user_id FROM course_run_enrollments WHERE course_run_id = ?
		  )
		ORDER BY u.username ASC, u.id ASC`, courseID, runID)
	if err != nil {
		return nil
	}
	defer rows.Close()

	var options []EnrollOption
	for rows.Next() {
		var o EnrollOption
		if err := rows.Scan(&o.CourseUserID, &o.Username, &o.Email); err != nil {
			continue
		}
		o.Text = o.Username + " (" + o.Email + ")"
		options = append(options, o)
	}
	return options
}

// RunEnrollments shows the run's enrolled participants and the enroll control.
func RunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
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

		tmpl.Render(w, "courses/course_run_enrollments.html", PageData{
			User:           user,
			Course:         course,
			CourseUser:     cu,
			Flash:          flash,
			ActiveTab:      "instructor",
			InstructorRuns: activeMenuRuns(db, course.ID, user.ID),
			Data: map[string]any{
				"Run":      run,
				"Enrolled": enrolledItems(db, course.ID, runID),
				"Options":  enrollOptions(db, course.ID, runID),
			},
		})
	}
}

// backToEnrollments is the redirect target for enroll/remove actions.
func backToEnrollments(slug string, runID int64) string {
	return "/courses/" + slug + "/instructor/courseruns/" + strconv.FormatInt(runID, 10) + "/enrollments/"
}

// RunEnrollPost enrolls a course participant in the run.
func RunEnrollPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, ok := loadRunForCourse(db, runID, course.ID)
		if !ok {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		cuID, err := strconv.ParseInt(r.FormValue("course_user_id"), 10, 64)
		if err != nil || cuID <= 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: "Choose a participant."})
			http.Redirect(w, r, backToEnrollments(slug, runID), http.StatusFound)
			return
		}

		var userID int64
		var username string
		err = db.QueryRow(`
			SELECT cu.user_id, u.username
			FROM course_users cu
			JOIN users u ON u.id = cu.user_id
			WHERE cu.id = ? AND cu.course_id = ? AND cu.is_participant = 1`,
			cuID, course.ID).Scan(&userID, &username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, backToEnrollments(slug, runID), http.StatusFound)
			return
		}

		var already int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`,
			runID, userID).Scan(&already)

		if already > 0 {
			SetFlash(w, FlashMessage{Type: "error", Message: fmt.Sprintf("%s is already enrolled in %s.", username, run.Title)})
		} else {
			var seq int
			db.QueryRow(`
				SELECT COUNT(*) FROM course_run_enrollments cre
				JOIN course_runs cr ON cr.id = cre.course_run_id
				WHERE cre.user_id = ? AND cr.course_id = ?`, userID, course.ID).Scan(&seq)
			_, err = db.Exec(`
				INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id, sequence)
				VALUES (?, ?, ?)`, userID, runID, seq+1)
			if err != nil {
				SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll participant."})
				http.Redirect(w, r, backToEnrollments(slug, runID), http.StatusFound)
				return
			}
			SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, run.Title)})
		}
		http.Redirect(w, r, backToEnrollments(slug, runID), http.StatusFound)
	}
}

// RunRemovePost removes a participant from the run.
func RunRemovePost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		targetID, _ := strconv.ParseInt(r.PathValue("userID"), 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, ok := loadRunForCourse(db, runID, course.ID)
		if !ok {
			http.NotFound(w, r)
			return
		}

		var username string
		err := db.QueryRow(`SELECT username FROM users WHERE id = ?`, targetID).Scan(&username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, backToEnrollments(slug, runID), http.StatusFound)
			return
		}

		db.Exec(`DELETE FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`, runID, targetID)
		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, run.Title)})
		http.Redirect(w, r, backToEnrollments(slug, runID), http.StatusFound)
	}
}
