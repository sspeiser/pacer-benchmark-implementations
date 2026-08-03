"""
Context processors for the courses app.

Provides shared context variables used by templates.
"""


def active_instructor_runs(request):
    """
    Add active course runs for the current instructor to template context.

    If there is a course in the URL and the user is an instructor, adds:
    - active_instructor_runs: list of Active CourseRuns where the user is assigned
    - string_course_run_id: the current course run ID as string (if on a run page)
    """
    from .models import CourseRun

    context = {
        "active_instructor_runs": [],
        "string_course_run_id": None,
    }

    if not request.user.is_authenticated:
        return context

    parts = request.path.split("/")

    # Extract course slug (parts[2] in /courses/<slug>/...)
    if len(parts) < 3 or not parts[2]:
        return context

    course_slug = parts[2]

    try:
        # Get active runs where user is the assigned instructor for this course
        runs = list(
            CourseRun.objects.filter(
                course__slug=course_slug,
                status="active",
                instructor=request.user,
            ).order_by("-start_date")
        )

        if runs:
            context["active_instructor_runs"] = runs
    except Exception:
        pass

    # Extract current run ID from URL if present
    for i, part in enumerate(parts):
        if part == "courseruns" and i + 1 < len(parts):
            next_part = parts[i + 1]
            try:
                context["string_course_run_id"] = str(int(next_part))
            except (ValueError, IndexError):
                pass
            break

    return context
