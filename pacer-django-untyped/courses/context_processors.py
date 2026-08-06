"""
Template context processors for the courses app.

These processors add common data that may be needed across multiple templates.
"""


def active_runs(request):
    """
    Provide the list of Active runs for which the requesting user is
    the assigned instructor, so the sidebar can link to them.
    """
    from django.core.exceptions import ImproperlyConfigured

    # Guard: need auth to determine "assigned" status
    if not hasattr(request, 'user') or not request.user.is_authenticated:
        return {"active_runs": []}

    user = request.user
    is_staff_or_super = user.is_staff or user.is_superuser

    # Only compute when we can identify the course from the path.
    parts = [p for p in request.path.strip("/").split("/") if p]
    if len(parts) < 2 or parts[0] != "courses":
        return {"active_runs": []}

    from courses.models import Course, CourseRun

    slug_candidate = parts[1]
    try:
        course = Course.objects.get(slug=slug_candidate)
    except (Course.DoesNotExist, ImproperlyConfigured):
        return {"active_runs": []}

    # Determine which runs to show.
    if is_staff_or_super:
        active = list(CourseRun.objects.filter(course=course, status="active"))
    else:
        # Non-staff instructors can only see runs they're the assigned instructor of.
        course_run_ids = CourseRun.objects.filter(instructor=user).values_list(
            "id", flat=True
        ).order_by("-start_date")
        active = list(
            CourseRun.objects.filter(
                id__in=course_run_ids,
                status="active",
                course=course,
            )
        )

    return {"active_runs": active}
