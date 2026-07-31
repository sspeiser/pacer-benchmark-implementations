import sys

with open('handlers/instructor.go', 'r') as f:
    content = f.read()

# 1. Filter staff users in InstructorOverview
old_overview = """	rows, err := db.Query(`
				SELECT u.id, u.email, u.first_name, u.last_name,
				       cu2.pace, cu2.granted_at
				FROM course_users cu2
				JOIN users u ON u.id = cu2.user_id
				WHERE cu2.course_id = ? AND cu2.is_participant = 1
				ORDER BY u.last_name, u.first_name`, course.ID)"""

new_overview = """	rows, err := db.Query(`
				SELECT u.id, u.email, u.first_name, u.last_name,
				       cu2.pace, cu2.granted_at
				FROM course_users cu2
				JOIN users u ON u.id = cu2.user_id
				WHERE cu2.course_id = ? AND cu2.is_participant = 1 AND u.is_staff = 0
				ORDER by u.last_name, u.first_name`, course.ID)"""

content = content.replace(old_overview, new_overview)

# 2. Update CourseRunOverview: filter staff and add run count
# This is a larger change, so I'll replace the whole function if possible or use multiple smaller ones.
# Let's try to identify the blocks.

# We need to update runOverviewParticipant struct
old_struct = """type runOverviewParticipant struct {
				User        models.User
				UnitsDone   int
				TotalUnits  int
				TestsDone   int
				TotalTests  int
				Failed      int
				NextUnit    string
				NextTest    string
				StatusLabel string
				StatusClass string
			}"""

new_struct = """type runOverviewParticipant struct {
				User        models.User
				RunCount    int
				UnitsDone   int
				TotalUnits  int
				TestsDone   int
				TotalTests  int
				Failed      int
				NextUnit    string
				NextTest    string
				StatusLabel string
				StatusClass string
			}"""

content = content.replace(old_struct, new_struct)

# Update the query and loop in CourseRunOverview
old_query = """			rows, err := db.Query(`
				SELECT u.id, u.email, u.username, u.first_name, u.last_name,
				       COALESCE(cu2.pace, 'normal')
				FROM course_run_enrollments cre
				JOIN users u ON u.id = cre.user_id
				LEFT JOIN course_users cu2 ON cu2.user_id = u.id AND cu2.course_id = ?
				WHERE cre.course_run_id = ?
				ORDER BY u.last_name, u.first_name, u.username`, course.ID, runID)"""

new_query = """			rows, err := db.Query(`
				SELECT u.id, u.email, u.username, u.first_name, u.last_name,
				       COALESCE(cu2.pace, 'normal'),
				       (SELECT COUNT(*) FROM course_run_enrollments cre2 WHERE cre2.user_id = u.id) as run_count
				FROM course_run_enrollments cre
				JOIN users u ON u.id = cre.user_id
				LEFT JOIN course_users cu2 ON cu2.user_id = u.id AND cu2.course_id = ?
				WHERE cre.course_run_id = ? AND u.is_staff = 0
				ORDER BY u.last_name, u.first_name, u.username`, course.ID, runID)"""

content = content.replace(old_query, new_query)

# Update the loop to scan RunCount
old_loop = """				var pace string
				if err := rows.Scan(&p.User.ID, &p.User.Email, &p.User.Username,
					&p.User.FirstName, &p.User.LastName, &pace); err != nil {
					continue
				}"""

new_loop = """				var pace string
				var runCount int
				if err := rows.Scan(&p.User.ID, &p.User.Email, &p.User.Username,
					&p.User.FirstName, &p.User.LastName, &pace, &runCount); err != nil {
					continue
				}
				p.RunCount = runCount"""

content = content.replace(old_loop, new_loop)

with open('handlers/instructor.go', 'w') as f:
    f.write(content)
