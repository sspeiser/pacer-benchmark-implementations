import sys

with open('handlers/instructor.go', 'r') as f:
    content = f.read()

# Update CourseRunEnrollments to provide target runs for moving
old_func_start = "func CourseRunEnrollments(db *sql.DB, tmpl TemplateRenderer) http.HandlerFunc {"
start_idx = content.find(old_func_start)

# Find the end of the function (approximate by looking for next func or the closing brace of Render)
end_idx = content.find("tmpl.Render(w, \"courses/course_run_enrollments.html\", PageData{", start_idx)
if end_idx != -1:
    # We need to insert logic before tmpl.Render
    
    # Let's find where the la-out for 'enrolled' is done
    insert_pos = content.find("enrolled = append(enrolled, row)", start_idx)
    if insert_pos != -1:
        # We need to wrap this in a loop that also fetches candidate runs
        # Actually, it might be easier to rewrite the whole function body of CourseRunEnrollments.
        pass

# Let's try a more surgical replacement for the data collection part.
old_data_collection = """			type enrolledRow struct {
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
			}"""

new_data_collection = """			type enrolledRow struct {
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
					
					// Fetch runs this participant is NOT already in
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
			}"""

content = content.replace(old_data_collection, new_data_collection)

with open('handlers/instructor.go', 'w') as f:
    f.write(content)
