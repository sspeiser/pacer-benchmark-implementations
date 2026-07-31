import sys

# We want to insert CourseRunMove before CourseRunUnenroll or similar.
# I'll just append it and then maybe the user will need to register it in main.go.
# Wait, I should check where it fits best.
# Let's find "func CourseRunUnenroll"

with open('handlers/instructor.go', 'r') as f:
    lines = f.readlines()

move_handler = """
// CourseRunMove moves a participant from one run to another.
func CourseRunMove(db *sql.DB) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		slug := r.PathValue("slug")
		runIDStr := r.PathValue("id")
		userIDStr := r.PathValue("userID")
		runID, _ := strconv.ParseInt(runIDStr, 10, 64)
		targetUserID, _ := strconv.ParseInt(userIDStr, 10, 64)

		course, _ := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		if err := r.ParseForm(); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		targetRunIDStr := r.FormValue("target_run_id")
		targetRunID, err := strconv.ParseInt(targetRunIDStr, 10, 64)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Invalid target run."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments", slug, runID), http.StatusSeeOther)
			return
		}

		// Verify the target run exists and belongs to this course
		var targetTitle string
		err = db.QueryRow(`SELECT title FROM course_runs WHERE id = ? AND course_id = ?`, targetRunID, course.ID).Scan(&targetTitle)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Target run not found."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments", slug, runID), http.StatusSeeOther)
			return
		}

		// Move participant: since it's just an enrollment record, 
		// "moving" usually means adding to target and removing from source.
		// But the spec says "a participant may be enrolled in more than one course run at once".
		// So moving is effectively a transfer.
		
		tx, err := db.Begin()
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		_, err = tx.Exec(`INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id, sequence)
			SELECT user_id, ?, sequence FROM course_run_enrollments WHERE user_id = ? AND course_run_id = ?`, 
			targetRunID, targetUserID, runID)
		if err != nil {
			tx.Rollback()
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not move participant."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments", slug, runID), http.StatusSeeOther)
			return
		}

		_, err = tx.Exec(`DELETE FROM course_run_enrollments WHERE course_run_id = ? AND user_id = ?`, runID, targetUserID)
		if err != nil {
			tx.Rollback()
			SetFlash(w, FlashMessage{Type: "error", Message: "Could not remove participant from source run."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments", slug, runID), http.StatusSeeOther)
			return
		}

		if err := tx.Commit(); err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Transaction failed."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments", slug, runID), http.StatusSeeOther)
			return
		}

		var username string
		db.QueryRow(`SELECT u.username FROM users u JOIN course_run_enrollments cre ON cre.user_id = u.id WHERE cre.user_id = ? LIMIT 1`, targetUserID).Scan(&username)

		SetFlash(w, FlashMessage{Type: "success", Message: fmt.Sprintf("Moved %s to %s.", username, targetTitle)})
		http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments", slug, runID), http.StatusSeeOther)
	}
}
"""

insert_idx = -1
for i, line in enumerate(lines):
    if "func CourseRunUnenroll" in line:
        insert_idx = i
        break

if insert_idx != -1:
    lines.insert(insert_idx, move_handler)

with open('handlers/instructor.go', 'w') as f:
    f.writelines(lines)
