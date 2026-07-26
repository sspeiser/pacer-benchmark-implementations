"""Context processors for course-related template data."""

from __future__ import annotations

from django.http import HttpRequest


def instructor_runs(request: HttpRequest) -> dict[str, list]:
    """
    Add the signed-in user's active instructor course runs to template context.

    Only runs where the user is the assigned instructor and status is Active.
    Used by the sidebar to render per-run navigation entries.
    """
    if not request.user.is_authenticated:
        return {"instructor_runs": []}

    from .models import CourseRun

    return {
        "instructor_runs": list(
            CourseRun.objects.filter(
                instructor=request.user,
                status=CourseRun.Status.ACTIVE,
            ).order_by("-start_date")
        ),
    }
