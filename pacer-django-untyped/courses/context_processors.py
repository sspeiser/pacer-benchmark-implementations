"""
Context processors for the courses application.
"""


def active_course_runs(request):
    """Inject active course runs assigned to the current instructor."""
    from .models import CourseRun, CourseUser

    if not request.user.is_authenticated:
        return {"instructor_runs": []}

    try:
        # Check if user is an instructor for any course
        cu = CourseUser.objects.filter(
            user=request.user,
            is_instructor=True,
        ).first()

        if not cu:
            return {"instructor_runs": []}

        # Return active runs where this user is the instructor
        runs = CourseRun.objects.filter(
            course=cu.course,
            status=CourseRun.CourseRunStatus.ACTIVE,
            instructor=request.user,
        ).order_by("start_date")

        return {
            "instructor_runs": list(runs),
        }
    except Exception:
        return {"instructor_runs": []}


def course_context(request):
    """Inject minimal course context into all templates."""
    from .models import Course, CourseUser

    if not request.user.is_authenticated:
        return {}

    # Check if we're currently viewing a course (from URL slug)
    path = request.path_info
    parts = [p for p in path.strip("/").split("/") if p]
    
    if len(parts) >= 1:
        from .models import CourseRun
        
        try:
            course = Course.objects.get(slug=parts[0])
            cu = CourseUser.objects.filter(user=request.user, course=course).first()
            
            context = {
                "course": course,
                "is_instructor": bool(cu and (cu.is_instructor or request.user.is_staff)),
                "is_participant": bool(cu and cu.is_participant),
            }
            
            # Also provide instructor runs for sidebar  
            if context["is_instructor"]:
                instructor_runs = CourseRun.objects.filter(
                    course=course,
                    status=CourseRun.CourseRunStatus.ACTIVE,
                    instructor=request.user,
                ).order_by("start_date")
                context["instructor_runs"] = list(instructor_runs)
            else:
                context["instructor_runs"] = []
            
            return context
        except Course.DoesNotExist:
            pass
    
    return {}
