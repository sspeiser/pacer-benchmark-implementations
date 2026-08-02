#!/usr/bin/env python3
with open('app/routers/courses.py', 'r') as f: lines = [l.rstrip() for l in f.readlines()]

for i, line in enumerate(lines):  # Line ~629-708 based on earlier verify_csrf grep showing 566 and 630
    print(f"{i+1}: {line}")
