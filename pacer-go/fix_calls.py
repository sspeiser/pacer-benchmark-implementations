#!/usr/bin/env python3
"""Fix all requireInstructor calls and add permission checks."""
import re

filepath = 'handlers/instructor.go'

with open(filepath, 'r') as f:
    lines = f.readlines()

new_lines = []
i = 0
while i < len(lines):
    line = lines[i]
    
    # Fix all non-3-return requireInstructor calls
    # Pattern: course, cu := requireInstructor(...) OR course, _ := requireInstructor(...)
    if 'requireInstructor(w, r, db, slug)' in line and ':=' in line:
        # Check if it's already 3-return style (has mayModify or _)
        is_new_style = ', mayModify' in line or ', _, _' in line
        
        if not is_new_style:
            # Determine what the second var should be
            m = re.search(r'(course,\s*(cu|_)\s*):=', line)
            if m:
                full_match = m.group(1)  # e.g. "course, cu" or "course, _"
                # Replace with 3-return
                prefix, suffix = line.split(':=', 1)
                new_line = prefix.rstrip().rstrip(',') + ', mayModify :=' + suffix
                lines[i] = new_line
        
    i += 1

# Write back  
with open(filepath, 'w') as f:
    f.writelines(lines)

print("Part 1 done: Fixed requireInstructor calls to use 3-return form")
