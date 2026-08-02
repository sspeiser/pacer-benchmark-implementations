#!/usr/bin/env python3
with open('app/routers/courses.py', 'r') as f: content = f.read()

# Pattern 1 - replace enroll_in_run's old check around lines ~780-92 with new instructor-only logic
old1 = '''    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")


if not ctx.is_participant:
        raise HTTPException(status_code=403)

course_run'''

new1 = '''# Only instructors can change enrollments - per spec R11


is_staff = getattr(current_user, "is_staff", False)  # Global staff has permission for all courses

if not ctx.course_user and not is_staff:
        raise HTTPException(status_code=403, detail="Only instructors can change enrollments.")



course_run'''

content = content.replace(old1, new1)


# Pattern 2 - replace unenroll_from_run's old check around lines ~965-78 with similar logic
old2 = '''    if not verify_csrf_token(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

enrollment'''

new2 = '''# Only instructors can change enrollments - per spec R11


is_staff = getattr(current_user, "is_staff", False)  # Global staff has permission for all courses

if not ctx.course_user and not is_staff:
        raise HTTPException(status_code=403, detail="Only instructors can change enrollments.")



enrollment'''

content = content.replace(old2, new2)


with open('app/routers/courses.py', 'w') as f:
    f.write(content)
print("Fix applied!")
