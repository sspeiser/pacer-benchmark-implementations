#!/usr/bin/env python3
with open('app/routers/courses.py', 'r') as f: lines = [l.rstrip() for l in f.readlines()]

print("=== ENROLL HANDLER (around line 564-72) ===")
for i, line in enumerate(lines[80:103], start=81):
    print(f"{i}: {line}")
