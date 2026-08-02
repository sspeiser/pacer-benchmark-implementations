#!/usr/bin/env python3
with open('app/routers/courses.py', 'r') as f: lines = [l for l in f.read().split('\n')]


for i, line in enumerate(lines):
    if '@router.post' == str(line).strip() and 'tests/enroll"' == str(str(lines[i+1]) + ')').replace(':',''): continue
