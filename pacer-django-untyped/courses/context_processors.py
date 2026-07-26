"""
Template context processors for the courses app.
"""


from .models import Course, CourseRun, CourseUser


def instructor_sidebar_runs(request):
    """
    Provide the signed-in user's Active course runs for the sidebar menu.

    Adds one entry per Active run the user is the assigned instructor of, so
    the instructor menu can link directly to each run's overview.
    """
    match = request.resolver_match
    if match is None:
        return {}

    slug = match.kwargs.get("slug")
    if not slug:
        return {}

    user = request.user
    if not user.is_authenticated:
        return {}

    course = Course.objects.filter(slug=slug).first()
    if course is None:
        return {}

    is_instructor = (
        user.is_staff
        or user.is_superuser
        or CourseUser.objects.filter(
            user=user, course=course, is_instructor=True
        ).exists()
    )
    if not is_instructor:
        return {}

    runs = CourseRun.objects.filter(
        course=course, status=CourseRun.Status.ACTIVE, instructor=user
    ).order_by("-start_date")

    return {"sidebar_instructor_runs": runs}
