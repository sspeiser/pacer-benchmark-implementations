"""
Template context processors for course-scoped pages.
"""


def my_course_runs(request):
    """
    Active course runs the signed-in user is the assigned instructor of,
    for the course attached to the request (set by @with_course_context).
    """
    course = getattr(request, "course", None)
    user = getattr(request, "user", None)
    if course is None or user is None or not user.is_authenticated:
        return {}
    return {"my_course_runs": course.active_runs_for_instructor(user)}
