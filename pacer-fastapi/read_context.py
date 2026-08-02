#!/usr/bin/env python3
with open('app/routers/courses.py', 'r') as f: lines = [l for l in f.read().split('\n')]

for line_num in [564, 571]:  # Around enroll_in_run's check
    print(f"\n=== Line {line_num+1} ===")
