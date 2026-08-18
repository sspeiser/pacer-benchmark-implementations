"""
Template context processors for course pages.

Provides the sidebar data (each run the signed-in user is the assigned
instructor of) without requiring every view to pass it explicitly.
"""


def my_course_runs(request):
    if not request.user.is_authenticated:
        return {}

    resolver_match = getattr(request, "resolver_match", None)
    if not resolver_match or resolver_match.app_name != "courses":
        return {}

    slug = resolver_match.kwargs.get("slug")
    if not slug:
        return {}

    from .models import CourseRun

    my_course_runs = (
        CourseRun.objects.filter(
            course__slug=slug,
            status=CourseRun.Status.ACTIVE,
            instructor=request.user,
        ).order_by("start_date")
    )

    return {"my_course_runs": my_course_runs}
