#!/usr/bin/env python3
with open('./app/routers/courses.py', 'r') as f: lines = [l.rstrip() for l in f.read().split('\n')]

for i, line in enumerate(lines):
    if '@router.post' in line and ('tests/enroll' in line or '/unenroll/' in line) and not '.register' in str(line.split('/')[-1] if '/' in line else ''):
        print(f"\n=== Handler starting at {i+1} ===")
        for j in range(i, min(len(lines), i+30)):
            marker = " >>>>> PARAMETER LIST ENDS <<<<<< HERE" if 'db: Session' in lines[j] or ')' == lines[j].strip()[-2:] else ""
            print(f"{j}: {lines[j]}{marker}")
