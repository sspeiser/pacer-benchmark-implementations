import sys

with open('handlers/instructor.go', 'r') as f:
    lines = f.readlines()

# Find CourseRunMove and replace its body
for i in range(len(lines)):
    if "func CourseRunMove" in lines[i]:
        start_idx = i
        brace_count = 0
        end_idx = -1
        for j in range(start_idx, len(lines)):
            brace_count += lines[j].count('{')
            brace_count -= lines[j].count('}')
            if brace_count == 0 and j > start_idx:
                end_idx = j
                break
        
        if end_idx != -1:
            new_func = """func CourseRunMove(db *sql.DB) http.HandlerFunc {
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

		var targetTitle string
		err = db.QueryRow(`SELECT title FROM course_runs WHERE id = ? AND course_id = ?`, targetRunID, course.ID).Scan(&targetTitle)
		if err != nil {
			SetFlash(w, FlashMessage{Type: "error", Message: "Target run not found."})
			http.Redirect(w, r, fmt.Sprintf("/courses/%s/instructor/courseruns/%d/enrollments", slug, runID), http.StatusSeeOther)
			return
		}

		tx, err := db.Begin()
		if err != nil {
			http.Error(w, "db error", http.StatusInternalServerError)
			return
		}

		var seq int
		db.QueryRow(`SELECT COUNT(*) FROM course_run_enrollments WHERE user_id = ? AND course_run_id IN (SELECT id FROM course_runs WHERE course_id = ?)`,
			targetUserID, course.ID).Scan(&seq)

		_, err = tx.Exec(`INSERT OR IGNORE INTO course_run_enrollments (user_id, course_run_id, sequence) VALUES (?, ?, ?)`, 
			targetUserID, targetRunID, seq+1)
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
}"""
            lines[start_idx:end_idx+1] = [new_func + "\n"]
            break

with open('handlers/instructor.go', 'w') as f:
    f.writelines(lines)
