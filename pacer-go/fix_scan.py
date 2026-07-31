import sys

with open('handlers/instructor.go', 'r') as f:
    lines = f.readlines()

for i in range(len(lines)):
    if 'rows.Scan(&p.User.ID, &p.User.Email, &p.User.Username,' in lines[i]:
        # We found the scan line. Now we need to:
        # 1. Insert 'var runCount int' before it.
        # 2. Add ', &runCount' to the Scan call.
        # 3. Insert 'p.RunCount = runCount' after the if block.
        
        lines[i-1] = lines[i-1].rstrip() + "\n" # ensure clean line
        lines.insert(i, "\t\t\tvar runCount int\n")
        
        # Modify the Scan call
        lines[i] = lines[i].replace(" &pace); err != nil {", " &pace, &runCount); err != nil {")
        
        # Find end of if block
        j = i + 1
        while j < len(lines) and '}' not in lines[j]:
            j += 1
        if j < len(lines):
            lines.insert(j + 1, "\t\t\tp.RunCount = runCount\n")
        break

with open('handlers/instructor.go', 'w') as f:
    f.writelines(lines)
