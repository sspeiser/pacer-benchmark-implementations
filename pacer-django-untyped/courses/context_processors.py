"""
Template context processors for the courses app.

Provides the instructor navigation with a direct entry per Active run the
signed-in user is the assigned instructor of.
"""


from .models import CourseRun


def instructor_nav(request):
    """
    Expose the Active runs the current user lectures for the current course.

    Returns an empty mapping outside of course pages or for anonymous users,
    so the sidebar simply renders no per-run entries there.
    """
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}

    match = getattr(request, "resolver_match", None)
    if not match:
        return {}

    slug = match.kwargs.get("slug")
    if not slug:
        return {}

    runs = CourseRun.objects.filter(
        course__slug=slug,
        status=CourseRun.Status.ACTIVE,
        instructor=user,
    ).order_by("-start_date")

    return {"instructor_active_runs": runs}
