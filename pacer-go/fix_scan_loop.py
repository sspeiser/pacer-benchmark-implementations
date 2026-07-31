import sys

with open('handlers/instructor.go', 'r') as f:
    lines = f.readlines()

# We want to replace lines 938-942 roughly
# But line numbers might have shifted slightly due to my previous edits.
# Let's search for the pattern.

new_scan_block = [
    "				var pace string\n",
    "				var runCount int\n",
    "				if err := rows.Scan(&p.User.ID, &p.User.Email, &p.User.Username,\n",
    "					&p.User.FirstName, &p.User.LastName, &pace, &runCount); err != nil {\n",
    "					continue\n",
    "				}\n",
    "				p.RunCount = runCount\n"
]

# Find the line where rows.Scan starts in CourseRunOverview
for i in range(len(lines)):
    if 'rows.Scan(&p.User.ID, &p.User.Email, &p.User.Username,' in lines[i]:
        # Found it! Now replace the block.
        # The block is:
        # var pace string
        # if err := rows.Scan(...) { ... }
        
        # Let's go back one line to remove 'var pace string'
        start_idx = i - 1
        end_idx = i + 4 # approx length of the if block
        
        # Replace it
        lines[start_idx:end_idx+1] = new_scan_block
        break

with open('handlers/instructor.go', 'w') as f:
    f.writelines(lines)
