"""Shared template context for course-related page chrome."""

from __future__ import annotations

from django.http import HttpRequest


def my_active_runs(request: HttpRequest) -> dict[str, object]:
    """
    Provide the Active runs the signed-in user is the assigned instructor of.

    Exposed to all templates so the sidebar can render a direct entry per run.
    """
    if not request.user.is_authenticated:
        return {}

    from .models import CourseRun

    runs = (
        CourseRun.objects.filter(instructor=request.user, status=CourseRun.Status.ACTIVE)
        .order_by("course__title", "-start_date")
    )
    return {"my_active_runs": runs}
