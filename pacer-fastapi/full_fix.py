#!/usr/bin/env python3
with open('./app/routers/courses.py', 'r') as f: lines = [l.strip() for l in f.read().split('\n')]

for i, line in enumerate(lines):
    if '@router.post' in line and ('tests/enroll' in line or '/unenroll/' in line) and not '.register' in line.split('/')[-1]:
        print(f"{i}: {line}")
