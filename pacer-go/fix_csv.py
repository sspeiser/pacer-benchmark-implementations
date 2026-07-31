import sys

with open('handlers/instructor.go', 'r') as f:
    lines = f.readlines()

for i in range(len(lines)):
    if 'cw.Write([]string{"Username", "Email",' in lines[i]:
        lines[i] = '			cw.Write([]string{"Username", "Email", "Course Runs", "Units Done", "Total Units", "Tests Done", "Total Tests", "Failed", "Next Unit", "Next Test", "Status"})\n'
        break

# Now find the loop and add runCount to CSV rows
for i in range(len(lines)):
    if 'cw.Write([]string{' in lines[i] and 'p.User.Username' in lines[i]:
        # This is likely inside a for loop
        # Let's replace that specific line.
        old_row = '						p.User.Username, p.User.Email,'
        new_row = '						p.User.Username, p.User.Email,\n						strconv.Itoa(p.RunCount),'
        lines[i] = lines[i].replace(old_row, new_row)

with open('handlers/instructor.go', 'w') as f:
    f.writelines(lines)
