import sys

with open('handlers/instructor.go', 'r') as f:
    content = f.read()

# 1. Restore boolToInt before ActiveRun
if 'type ActiveRun struct {' in content:
    parts = content.split('// ActiveRun is a minimal representation of a course run for navigation.\n')
    bool_to_int = (
        "func boolToInt(b bool) int {\n"
        "\tif b {\n"
        "\t\treturn 1\n"
        "\t}\n"
        "\treturn 0\n"
        "}\n\n"
        "// ActiveRun is a minimal representation of a course run for navigation.\n"
    )
    content = content.replace('// ActiveRun is a minimal representation of a course run for navigation.\n', bool_to_int, 1)

# 2. Fix CourseRunEnrollmentsPost
old_post = """func CourseRunEnrollmentsPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)

		if course == nil {
			return
		}

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		userIDStr := r.FormValue("course_user_id")
		if userIDStr == "" {
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/enrollments", http.StatusSeeOther)
			return
		}
		userID, _ := strconv.ParseInt(userIDStr, 10, 64)

		// Get participant username for message
		var username string
		err = db.QueryRow(`SELECT u.username FROM users u JOIN course_users cu ON cu.user_id = u.id WHERE cu.user_id = ? AND cu.course_id = ?`, userID, course.ID).Scan(&username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/enrollments", http.StatusSeeOther)
			return
		}

		// Count existing enrollments to set sequence (simplification from CourseTests)
		var seq int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id IN (SELECT id FROM course_runs WHERE course_id = ?)`, userID, course.ID).Scan(&seq)

		_, err = db.Exec(`INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id, sequence) VALUES (?, ?, ?)`, userID, runID, seq+1)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll participant."})
		} else {
			SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, run.Title)})
		}

		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/enrollments", http.StatusSeeOther)
	}
}"""

new_post = """func CourseRunEnrollmentsPost(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}

		userIDStr := r.FormValue("course_user_id")
		if userIDStr == "" {
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/enrollments", http.StatusSeeOther)
			return
		}
		userID, _ := strconv.ParseInt(userIDStr, 10, 64)

		// Get participant username for message
		var username string
		err = db.QueryRow(`SELECT u.username FROM users u JOIN course_users cu ON cu.user_id = u.id WHERE cu.user_id = ? AND cu.course_id = ?`, userID, course.ID).Scan(&username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/enrollments", http.StatusSeeOther)
			return
		}

		// Count existing enrollments to set sequence (simplification from CourseTests)
		var seq int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id IN (SELECT id FROM course_runs WHERE course_id = ?)`, userID, course.ID).Scan(&seq)

		_, err = db.Exec(`INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id, sequence) VALUES (?, ?, ?)`, userID, runID, seq+1)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not enroll participant."})
		} else {
			SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Enrolled %s in %s.", username, run.Title)})
		}

		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/enrollments", http.StatusSeeOther)
	}
}"""
content = content.replace(old_post, new_post)

# 3. Fix CourseRunRemoveEnrollment
old_remove = """func CourseRunRemoveEnrollment(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		userID, _ := strconv.ParseInt(r.PathValue("userId"), 10, 64)

		if course == nil {
			return
		}

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		var username string
		err = db.QueryRow(`SELECT u.username FROM users u JOIN course_users cu ON cu.user_id = u.id WHERE cu.user_id = ? AND cu.course_id = ?`, userID, course.ID).Scan(&username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/enrollments", http.StatusSeeOther)
			return
		}

		_, err = db.Exec(`DELETE FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`, userID, runID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not remove participant."})
		} else {
			SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, run.Title)})
		}

		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/enrollments", http.StatusSeeOther)
	}
}"""

new_remove = """func CourseRunRemoveEnrollment(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		userID, _ := strconv.ParseInt(r.PathValue("userId"), 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		var username string
		err = db.QueryRow(`SELECT u.username FROM users u JOIN course_users cu ON cu.user_id = u.id WHERE cu.user_id = ? AND cu.course_id = ?`, userID, course.ID).Scan(&username)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Participant not found."})
			http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/enrollments", http.StatusSeeOther)
			return
		}

		_, err = db.Exec(`DELETE FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`, userID, runID)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not remove participant."})
		} else {
			SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Removed %s from %s.", username, run.Title)})
		}

		http.Redirect(w, r, "/courses/"+slug+"/instructor/courseruns/"+strconv.FormatInt(runID, 10)+"/enrollments", http.StatusSeeOther)
	}
}"""
content = content.replace(old_remove, new_remove)

with open('handlers/instructor.go', 'w') as f:
    f.write(content)
