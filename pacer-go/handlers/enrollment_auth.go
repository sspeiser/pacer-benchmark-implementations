package handlers

import (
	"database/sql"
	"net/http"

	"pacer/models"
)

// requireInstructorEnroll checks instructor access for enrollment management
// endpoints. Unlike the blanket requireInstructor, this redirects non-instructors
// to the course overview with a flash message explaining they lack permission,
// so participants are properly informed rather than seeing a raw 403.
func requireInstructorEnroll(w http.ResponseWriter, r *http.Request, db *sql.DB, slug string) (*models.Course, *models.CourseUser) {
	user := MustGetUser(r)
	course, cu, err := LoadCourseAndCourseUser(db, slug, user.ID)
	if err != nil || course == nil {
		http.NotFound(w, r)
		return nil, nil
	}
	if cu == nil || !cu.IsInstructor {
		SetFlash(w, FlashMessage{Type: "error", Message: "Only instructors can manage enrollments."})
		http.Redirect(w, r, "/courses/"+slug, http.StatusFound)
		return nil, nil
	}
	return course, cu
}
