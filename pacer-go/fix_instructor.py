import sys

with open('handlers/instructor.go', 'r') as f:
    content = f.read()

# Fix struct
if "RunCount" not in content:
    print("Adding RunCount to struct...")
    import re
    content = re.sub(r"(type runOverviewParticipant struct \{)", r"\1\n\t\tRunCount    int", content)

# Fix scan loop
if 'p.RunCount =' not in content:
    print("Fixing scan loop...")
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
