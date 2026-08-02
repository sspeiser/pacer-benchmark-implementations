#!/usr/bin/env python3
with open('app/routers/courses.py', 'r') as f: lines = [l.rstrip() for l in f.readlines()]

for i, line in enumerate(lines):
    if '@router.post("/{slug}/tests/unenroll/{enrollment_id}")' == line.strip():
        print(f"\n=== UNENROLL HANDLER at {i+1} ===")
