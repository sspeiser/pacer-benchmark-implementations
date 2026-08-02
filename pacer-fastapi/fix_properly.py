#!/usr/bin/env python3
"""Fix enrollment handlers by reading actual content and replacing correctly."""

with open('app/routers/courses.py', 'r') as f: lines = [l for l in f.read().split('\n')]


# Find line numbers where enroll_in_run handler has if not ctx.is_participant pattern (around 820)
enroll_check_lines = []
unenroll_check_lines = []

for i, line in enumerate(lines):
    if 'if not ctx.is_participant:' in str(line):
        # Check if this is the enroll or unenroll handler by looking at context around it (15 lines before)
        start_idx = max(0, i-30)  # Look back ~29 lines for @router.post decorator
        found_decorator = False

        for j in range(start_idx, min(len(lines), i)):
            if '@router.post("/{slug}/tests/' in str(lines[j]) and 'register' not in str(lines[j]):
                found_decorator = True
                break

        if found_decorator:
            print(f"Found ctx.is_participant check at line {i+1}")


print("Checking file content...")
