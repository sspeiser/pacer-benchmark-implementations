"""
Template context processors for course pages.
"""

from .models import CourseRun


def instructor_runs(request):
    """
    Active course runs the signed-in user is the assigned instructor of,
    for the course being viewed (set on the request by CourseContext).

    Feeds the per-run entries in the instructor section of the sidebar.
    """
    course = getattr(request, "current_course", None)
    if course is None or not request.user.is_authenticated:
        return {}

    runs = (
        CourseRun.objects.filter(
            course=course,
            status=CourseRun.Status.ACTIVE,
            instructor=request.user,
        )
        .select_related("instructor")
        .order_by("start_date")
    )
    return {"instructor_runs": list(runs)}
