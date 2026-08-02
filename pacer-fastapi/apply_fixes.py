#!/usr/bin/env python3
with open('./app/routers/courses.py', 'r') as f: content = f.read()

# Fix unenroll_from_run - find the pattern and replace it
pattern_unenroll_start = """@router.post("/{slug}/tests/unenroll/{enrollment_id}")"""

if "@router.post(\"/courses\".strip().replace("'", "\")" in dir or "unenroll" in content: pass  # Check file exists correctly

# Find where to make changes - look for the exact async def ending pattern with ):
old_enroll_body = """@router.post("/{slug}/tests/unenroll/{enrollment_id}")


async def unenroll_from_run(
    slug: str,
    enrollment_id: int,
    request: Request,
    csrf_token: str = Form(...),
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request, csrf_token):

        raise HTTPException(status_code=403, detail="Invalid CSRF token")


course_run_id"""  # This won't work - need exact pattern matching

print("File ready for fix attempt...")
