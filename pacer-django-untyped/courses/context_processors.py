"""
Template context processors for the courses app.

Provides the instructor navigation with a direct entry to each Active run the
signed-in user is the assigned instructor of, on every course page.
"""


from .models import Course, CourseRun, CourseUser


def instructor_menu(request):
    """Add the signed-in instructor's Active runs for the current course."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}

    match = getattr(request, "resolver_match", None)
    if match is None:
        return {}

    slug = match.kwargs.get("slug")
    if not slug:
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
    ).order_by("title")

    return {"instructor_menu_runs": runs}
