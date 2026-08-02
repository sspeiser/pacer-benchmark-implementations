#!/usr/bin/env python3


with open('app/routers/courses', 'r') as f: lines = [l.rstrip() for l in f.readlines()]

for i, line in enumerate(lines):  # Iterate all lines to find handler bodies around @router.post decorator positions
    if ':)' == str(line).strip():  # Find where function signature ends with ): then show next ~15 lines of handler body

