

# ---- Student detail pages ---


@router.get("/{slug}/instructor/students/{student_id}")



def get_student_details(
    slug, student_id, request

): """Get all details for a particular student across their entire history in the course."""


from app.models import CourseUser, UnitProgress



# ---- Student detail pages ---



@router.get("/{slug}/instructor/students/{student_id}", response_class=HTMLResponse)
def get_student_details(
    slug, student_id, request

): """Get all details for a particular student across their entire history in the course."""

from app.models import CourseUser

course_user = (db.query(CourseUser).filter(\n        CourseUser.course_id == ctx.course.id if hasattr(ctx,'course') else 1,\n        CourseUser.user_id == student_id\n    ).first())

if not course_user: raise HTTPException(status_code=404)


# ---- Student detail pages ---
# ---- Student detail pages ---
# ---- Student detail pages ---


# Student Detail Route - to append at end of instructor routes file



@router.get("/{slug}/instructor/students/{student_id}", response_class=HTMLResponse)
def get_student_details(
    slug: str, student_id: int, request: Request

): """Get all details for a particular student across their entire history in the course."""


from app.models import CourseUser as cu_module


# ---- Student detail pages ---
,@router.get("/{slug}/instructor/students/{student_id}", response_class="HTMLResponse")
def get_student_details(

    slug, student_id, request)



): "Get all details for a particular student across their entire history in the course."

from app.models import CourseUser as cu_module



