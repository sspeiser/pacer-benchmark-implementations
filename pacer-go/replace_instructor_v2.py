import sys

with open('handlers/instructor.go', 'r') as f:
    content = f.read()

# Use a simpler search string to find the area, then use regex or something
import re

# Filter staff in InstructorOverview
# The original query is around line 80-86
# Look for the pattern and replace it.
pattern_overview = r"WHERE cu2\.course_id = \? AND cu2\.is_participant = 1\s+ORDER BY u\.last_name, u\.first_name"
replacement_overview = "WHERE cu2.course_id = ? AND cu2.is_participant = 1 AND u.is_staff = 0\n				ORDER BY u.last_name, u.first_name"

content = re.sub(pattern_overview, replacement_overview, content)

# Update CourseRunOverview
# Struct
content = content.replace("User        models.User\n				UnitsDone   int", "User        models.User\n				RunCount    int\n				UnitsDone   int")

# Query
pattern_query = r"WHERE cre\.course_run_id = \? \s+ORDER BY u\.last_name, u\.first_name, u\.username"
replacement_query = "WHERE cre.course_run_id = ? AND u.is_staff = 0\n				ORDER BY u.last_name, u.first_name, u.username"
content = re.sub(pattern_query, replacement_query, content)

# This is harder because I need to add the RunCount column in the SELECT.
# Let's just replace the whole query block.
old_q_block = """			rows, err := db.Query(`
				SELECT u.id, u.email, u.username, u.first_name, u.last_name,
				       COALESCE(cu2.pace, 'normal')
				FROM course_run_enrollments cre
				JOIN users u ON u.id = cre.user_id
				LEFT JOIN course_users cu2 ON cu2.user_id = u.id AND cu2.course_id = ?
				WHERE cre.course_run_id = ?
				ORDER BY u.last_name, u.first_name, u.username`, course.ID, runID)"""

new_q_block = """			rows, err := db.Query(`
				SELECT u.id, u.email, u.username, u.first_name, u.last_name,
				       COALESCE(cu2.pace, 'normal'),
				       (SELECT COUNT(*) FROM course_run_enrollments cre2 WHERE cre2.user_id = u.id) as run_count
				FROM course_run_enrollments cre
				JOIN users u ON u.id = cre.user_id
				LEFT JOIN course_users cu2 ON cu2.user_id = u.id AND cu2.course_id = ?
				WHERE cre.course_run_id = ? AND u.is_staff = 0
				ORDER BY u.last_name, u.first_name, u.username`, course.ID, runID)"""

content = content.replace(old_q_block, new_q_block)

# Update scan loop
old_scan = """				var pace string
				if err := rows.Scan(&p.User.ID, &p.User.Email, &p.User.Username,
					&p.User.FirstName, &p.User.LastName, &pace); err != nil {
					continue
				}"""

new_scan = """				var pace string
				var runCount int
				if err := rows.Scan(&p.User.ID, &p.User.Email, &p.User.Username,
					&p.User.FirstName, &p.User.LastName, &pace, &runCount); err != nil {
					continue
				}
				p.RunCount = runCount"""

content = content.replace(old_scan, new_scan)

with open('handlers/instructor.go', 'w') as f:
    f.write(content)
