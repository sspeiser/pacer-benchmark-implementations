package handlers

import (
	"database/sql"
	"encoding/csv"
	"fmt"
	"net/http"
	"strconv"
	"strings"

	"pacer/models"
	"pacer/services"
)

type runParticipant struct {
	ID                                                   int64
	Username, Email, Name                                string
	UnitsDone, TotalUnits, TestsDone, TotalTests, Failed int
	NextUnit, NextTest, Status, StatusLabel              string
}

func runPage(db *sql.DB, w http.ResponseWriter, r *http.Request, slug string) (*models.Course, *models.CourseUser, *models.CourseRun, bool) {
	c, cu := requireInstructor(w, r, db, slug)
	if c == nil {
		return nil, nil, nil, false
	}
	id, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
	run, e := loadCourseRun(db, id, c.ID)
	if e != nil {
		http.NotFound(w, r)
		return nil, nil, nil, false
	}
	return c, cu, run, true
}
func activeRunNav(db *sql.DB, courseID, userID int64) []RunListRow {
	rows, _ := db.Query(`SELECT id,title FROM course_runs WHERE course_id=? AND instructor_id=? AND status='active' ORDER BY id`, courseID, userID)
	var out []RunListRow
	if rows != nil {
		defer rows.Close()
		for rows.Next() {
			var x RunListRow
			rows.Scan(&x.ID, &x.Title)
			out = append(out, x)
		}
	}
	return out
}

func runStatus(s string) string {
	switch s {
	case "GREEN":
		return "On track"
	case "YELLOW":
		return "Behind"
	default:
		return "At risk"
	}
}

func CourseRunOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		c, cu, run, ok := runPage(db, w, r, slug)
		if !ok {
			return
		}
		var instructor sql.NullString
		db.QueryRow(`SELECT username FROM users WHERE id=?`, run.InstructorIDValue()).Scan(&instructor)
		ins := "Needs review"
		if instructor.Valid && instructor.String != "" {
			ins = instructor.String
		}
		var totalU, totalT int
		db.QueryRow(`SELECT COUNT(*) FROM units WHERE course_id=?`, c.ID).Scan(&totalU)
		db.QueryRow(`SELECT COUNT(*) FROM tests WHERE course_id=?`, c.ID).Scan(&totalT)
		rows, _ := db.Query(`SELECT u.id,u.username,u.email,u.first_name,u.last_name,cu.pace FROM course_run_enrollments e JOIN users u ON u.id=e.user_id JOIN course_users cu ON cu.user_id=u.id AND cu.course_id=? WHERE e.course_run_id=? ORDER BY u.username`, c.ID, run.ID)
		defer func() {
			if rows != nil {
				rows.Close()
			}
		}()
		pc := services.NewProgressCalculator(db, *c)
		var ps []runParticipant
		for rows != nil && rows.Next() {
			var p runParticipant
			var first, last, pace string
			rows.Scan(&p.ID, &p.Username, &p.Email, &first, &last, &pace)
			p.Name = strings.TrimSpace(first + " " + last)
			if p.Name == "" {
				p.Name = p.Username
			}
			p.TotalUnits = totalU
			p.TotalTests = totalT
			db.QueryRow(`SELECT COUNT(*) FROM unit_progress up JOIN units u ON u.id=up.unit_id WHERE up.user_id=? AND u.course_id=? AND up.finished_at IS NOT NULL`, p.ID, c.ID).Scan(&p.UnitsDone)
			db.QueryRow(`SELECT COUNT(*) FROM test_registrations tr JOIN tests t ON t.id=tr.test_id WHERE tr.user_id=? AND t.course_id=?`, p.ID, c.ID).Scan(&p.TestsDone)
			db.QueryRow(`SELECT COUNT(*) FROM test_registrations tr JOIN tests t ON t.id=tr.test_id JOIN test_results r ON r.test_registration_id=tr.id WHERE tr.user_id=? AND t.course_id=? AND r.passed=0`, p.ID, c.ID).Scan(&p.Failed)
			s, _ := pc.ParticipantStatus(p.ID, pace)
			p.Status = s
			p.StatusLabel = runStatus(s)
			p.NextUnit = "—"
			p.NextTest = "—"
			ps = append(ps, p)
		}
		if r.URL.Query().Get("format") == "csv" {
			w.Header().Set("Content-Type", "text/csv")
			cw := csv.NewWriter(w)
			cw.Write([]string{"Email", "Units", "Tests", "Failed", "Status"})
			for _, p := range ps {
				cw.Write([]string{p.Email, fmt.Sprintf("%d/%d", p.UnitsDone, p.TotalUnits), fmt.Sprintf("%d/%d", p.TestsDone, p.TotalTests), strconv.Itoa(p.Failed), p.StatusLabel})
			}
			cw.Flush()
			return
		}
		tmpl.Render(w, "courses/course_run_overview.html", PageData{User: user, Course: c, CourseUser: cu, Flash: ConsumeFlash(w, r), ActiveTab: "instructor", Data: map[string]any{"Run": run, "Participants": ps, "Instructor": ins, "StatusLabel": run.StatusLabel(), "ActiveRuns": activeRunNav(db, c.ID, user.ID)}})
	}
}

func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		c, cu, run, ok := runPage(db, w, r, slug)
		if !ok {
			return
		}
		type person struct {
			ID              int64
			Username, Email string
		}
		var enrolled []person
		rows, _ := db.Query(`SELECT u.id,u.username,u.email FROM course_run_enrollments e JOIN users u ON u.id=e.user_id WHERE e.course_run_id=? ORDER BY u.username`, run.ID)
		if rows != nil {
			for rows.Next() {
				var p person
				rows.Scan(&p.ID, &p.Username, &p.Email)
				enrolled = append(enrolled, p)
			}
			rows.Close()
		}
		candRows, _ := db.Query(`SELECT u.id,u.username,u.email FROM course_users cu JOIN users u ON u.id=cu.user_id WHERE cu.course_id=? AND cu.is_participant=1 AND NOT EXISTS (SELECT 1 FROM course_run_enrollments e WHERE e.course_run_id=? AND e.user_id=u.id) ORDER BY u.username`, c.ID, run.ID)
		var candidates []person
		if candRows != nil {
			for candRows.Next() {
				var p person
				candRows.Scan(&p.ID, &p.Username, &p.Email)
				candidates = append(candidates, p)
			}
			candRows.Close()
		}
		tmpl.Render(w, "courses/course_run_enrollments.html", PageData{User: user, Course: c, CourseUser: cu, Flash: ConsumeFlash(w, r), ActiveTab: "instructor", Data: map[string]any{"Run": run, "Participants": enrolled, "Candidates": candidates, "ActiveRuns": activeRunNav(db, c.ID, user.ID)}})
	}
}
func CourseRunEnroll(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		c, _, run, ok := runPage(db, w, r, slug)
		if !ok {
			return
		}
		id, _ := strconv.ParseInt(r.FormValue("course_user_id"), 10, 64)
		var username string
		var userID int64
		db.QueryRow(`SELECT u.id FROM course_users cu JOIN users u ON u.id=cu.user_id WHERE cu.id=? AND cu.course_id=? AND cu.is_participant=1`, id, c.ID).Scan(&userID)
		db.QueryRow(`SELECT username FROM users WHERE id=?`, userID).Scan(&username)
		if username != "" {
			db.Exec(`INSERT OR IGNORE INTO course_run_enrollments(user_id,course_run_id,sequence) VALUES(?,?,0)`, userID, run.ID)
			SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, run.Title)})
		}
		http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, run.ID), http.StatusSeeOther)
	}
}
func CourseRunRemoveEnrollment(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		_, _, run, ok := runPage(db, w, r, slug)
		if !ok {
			return
		}
		id, _ := strconv.ParseInt(r.PathValue("userID"), 10, 64)
		var username string
		db.QueryRow(`SELECT username FROM users WHERE id=?`, id).Scan(&username)
		db.Exec(`DELETE FROM course_run_enrollments WHERE course_run_id=? AND user_id=?`, run.ID, id)
		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, run.Title)})
		http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments/", slug, run.ID), http.StatusSeeOther)
	}
}
