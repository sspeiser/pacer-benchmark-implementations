#!/usr/bin/env python3
with open('./app/routers/courses.py', 'r') as f:
    lines = [l.rstrip() for l in f.readlines()]

# Find where unenroll_from_run's async def ends with ): and handler body starts after it
for i, line in enumerate(lines):
    if ':)' in line.strip():  # This marks end of param list followed by closing paren
        print(f"Line {i+1}: '{line}' - END OF PARAMS FOUND")
