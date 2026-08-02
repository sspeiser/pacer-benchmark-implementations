#!/usr/bin/env python3
"""Fix enrollment handlers by replacing exact patterns from actual file content."""

with open('app/routers/courses.py', 'r') as f: lines = [l for l in f.read().split('\n')]


# The OLD pattern we need to replace (from git diff output):
old_pattern_multiline_str1 = '''    if not ctx.is_participant:
        raise HTTPException(status_code=403)

course_run'''

new_content_str1 = '''# Only instructors can change enrollments - per spec R11


is_staff = getattr(current_user, "is_staff", False)  # Global staff has permission for all courses

if not ctx.course_user and not is_staff:
        raise HTTPException(status_code=403, detail="Only instructors can change enrollments.")



course_run'''

# The OLD pattern from second occurrence (register handler - shouldn't be changed!)

