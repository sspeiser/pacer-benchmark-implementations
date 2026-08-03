"""
Context processors for the courses app.
"""


def instructor_runs(request):
    """
    Add instructor_active_runs and active_course_run_id to template context.

    instructor_active_runs: Active runs where the user is the assigned instructor.
    active_course_run_id: The current course run ID if we're on a run-specific page.
    """
    result = {}

    if not request.user.is_authenticated:
        return result

    # Try to get active_course_run_id from URL kwargs (set by resolve)
    if hasattr(request, "resolver_match") and request.resolver_match:
        run_id = request.resolver_match.kwargs.get("course_run_id")
        if run_id:
            result["active_course_run_id"] = int(run_id)

    # Only load runs for authenticated users who are instructors somewhere
    try:
        from .models import CourseRun

        instructor_runs_qs = CourseRun.objects.filter(
            status="active",
            course__course_users__user=request.user,
            course__course_users__is_instructor=True,
            instructor=request.user,
        ).distinct()

        if instructor_runs_qs.exists():
            result["instructor_active_runs"] = instructor_runs_qs.select_related(
                "course"
            ).order_by("-start_date")
    except Exception:
        pass  # Avoid breaking pages on startup/db issues

    return result
