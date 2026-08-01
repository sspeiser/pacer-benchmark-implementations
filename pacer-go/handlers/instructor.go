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
)

// requireInstructor checks that the current user is an instructor for the course.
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

func InstructorDashboard(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)
		course, cu := requireInstructor(w, r, db, slug)
		if course == nil { return }

		var participantCount, requestCount, runCount int
		db.QueryRow(`SELECT COUNT(*) FROM course_users WHERE course_id = ? AND is_participant = 1`, course.ID).Scan(&participantCount)
		db.QueryRow(`SELECT COUNT(*) FROM course_access_requests WHERE course_id = ?`, course.ID).Scan(&requestCount)
		db.QueryRow(`SELECT COUNT(*) FROM course_runs WHERE course_id = ?`, course.ID).Scan(&runCount)

		tmpl.Render(w, "courses/instructor_dashboard.html", PageData{User: user, Course: course, CourseUser: cu, Flash: flash, ActiveTab: "instructor", Data: map[string]any{"ParticipantCount": participantCount, "RequestCount": requestCount, "RunCount": runCount}})
	}
}

func InstructorOverview(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		flash := ConsumeFlash(w, r)
		course, cu := requireInstructor(w, r, db, slug)
		if course == nil { return }

		rows, err := db.Query(`SELECT u.id, u.email, u.first_name, u.last_name,cu2.pace, cu2.granted_at FROM course_users cu2 JOIN users u ON u.id = cu2.user_id WHERE cu2.course_id = ? AND cu2.is_participant = 1 ORDER BY u.last_name`, course.ID)
		if err != nil { http.Error(w, "db error", http.StatusInternalServerError); return }
		defer rows.Close()

		type ParticipantRow struct{ User models.User Pace string GrantedAt time.Time Status string UnitsDone int TotalUnits int }
		var participants []ParticipantRow
		for rows.Next() {
			if err := rows.Scan(&participant[len(participants)].User.ID, &participants[0].Pace,&participants[1].GrantedAt); err != nil; continue }

