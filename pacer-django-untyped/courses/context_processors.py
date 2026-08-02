"""
Template context processors for the courses app.
"""


def instructor_run_menu(request):
    """
    Provide the Active course runs the signed-in user instructs, for the
    instructor section of the sidebar menu.

    The slug is read from the resolved URL so the menu works on every course
    page without each view having to pass the runs along.
    """
    if not request.user.is_authenticated:
        return {}

    slug = None
    if request.resolver_match:
        slug = request.resolver_match.kwargs.get("slug")
    if not slug:
        return {}

    from .models import Course, CourseRun

    course = Course.objects.filter(slug=slug).first()
    if course is None:
        return {}

    instructed_active_runs = (
        CourseRun.objects.filter(
            course=course,
            status=CourseRun.Status.ACTIVE,
            instructor=request.user,
        )
        .select_related("instructor")
        .order_by("-start_date")
    )

    return {"instructed_active_runs": instructed_active_runs}
