#!/usr/bin/env python3
with open('app/routers/courses.py', 'r') as f: lines = [l.rstrip() for l in f.readlines()]

for i, line in enumerate(lines):
    if str(line).strip().startswith('@router.post'):
        print(f"\n--- Line {i+1}: ---")
        next_line = lines[i + 2].strip()
        print(next_line)
