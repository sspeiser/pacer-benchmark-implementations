import sys

with open('handlers/instructor.go', 'r') as f:
    content = f.read()

old_enroll = """func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		type enrolledRow struct {
			UserID   int64
			Username string
			Email    string
		}
		var enrolled []enrolledRow
		eRows, err := db.Query(`
			SELECT u.id, u.username, u.email
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.course_run_id = ?
			ORDER BY u.username`, runID)
		if err == nil {
			for eRows.Next() {
				var row enrolledRow
				eRows.Scan(&row.UserID, &row.Username, &row.Email)
				enrolled = append(enrolled, row)
			}
			eRows.Close()
		}

		type candidateRow struct {
			CourseUserID int64
			Username     string
			Email        string
		}
		var candidates []candidateRow
		cRows, err := db.Query(`
			SELECT cu2.id, u.username, u.email
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.course_id = ? AND cu2.is_participant = 1
			  AND u.id NOT IN (SELECT user_id FROM course_run_enrollments WHERE course_run_id = ?)
			ORDER BY u.username`, course.ID, runID)
		if err == nil {
			for cRows.Next() {
				var row candidateRow
				cRows.Scan(&row.CourseUserID, &row.Username, &row.Email)
				candidates = append(candidates, row)
			}
			cRows.Close()
		}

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
}"""

new_enroll = """func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user := MustGetUser(r)
		slug := r.PathValue("slug")
		runID, _ := strconv.ParseInt(r.PathValue("id"), 10, 64)
		flash := ConsumeFlash(w, r)

		course, cu := requireInstructor(w, r, db, slug)
		if course == nil {
			return
		}

		run, err := loadCourseRun(db, runID, course.ID)
		if err != nil {
			http.NotFound(w, r)
			return
		}

		type enrolledRow struct {
			UserID     int64
			Username   string
			Email      string
			TargetRuns []models.CourseRun
		}
		var enrolled []enrolledRow
		eRows, err := db.Query(`
			SELECT u.id, u.username, u.email
			FROM course_run_enrollments cre
			JOIN users u ON u.id = cre.user_id
			WHERE cre.course_run_id = ?
			ORDER BY u.username`, runID)
		if err == nil {
			for eRows.Next() {
				var row enrolledRow
				eRows.Scan(&row.UserID, &row.Username, &row.Email)

				var otherRuns []models.CourseRun
				orRows, err := db.Query(`
					SELECT cr.id, cr.title FROM course_runs cr
					WHERE cr.course_id = ? AND cr.id != ? 
					AND cr.id NOT IN (SELECT course_run_id FROM course_run_enrollments WHERE user_id = ?)
					ORDER BY cr.title`, course.ID, runID, row.UserID)
				if err == nil {
					for orRows.Next() {
						var cr models.CourseRun
						orRows.Scan(&cr.ID, &cr.Title)
						otherRuns = append(otherRuns, cr)
					}
					orRows.Close()
				}
				row.TargetRuns = otherRuns
				enrolled = append(enrolled, row)
			}
			eRows.Close()
		}

		type candidateRow struct {
			CourseUserID int64
			Username     string
			Email        string
		}
		var candidates []candidateRow
		cRows, err := db.Query(`
			SELECT cu2.id, u.username, u.email
			FROM course_users cu2
			JOIN users u ON u.id = cu2.user_id
			WHERE cu2.course_id = ? AND cu2.is_participant = 1
			  AND u.id NOT IN (SELECT user_id FROM course_run_enrollments WHERE course_run_id = ?)
			ORDER BY u.username`, course.ID, runID)
		if err == nil {
			for cRows.Next() {
				var row candidateRow
				cRows.Scan(&row.CourseUserID, &row.Username, &row.Email)
				candidates = append(candidates, row)
			}
			cRows.Close()
		}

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
}"""

content = content.replace(old_enroll, new_enroll)

with open('handlers/instructor.go', 'w') as f:
    f.write(content)
