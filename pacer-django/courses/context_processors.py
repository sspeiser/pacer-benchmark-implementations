"""
Template context processors for the courses app.
"""

from __future__ import annotations

from typing import Any

from .models import CourseRun


def instructor_active_runs(request: Any) -> dict[str, list[CourseRun]]:
    """
    Active course runs the signed-in user is the assigned instructor of.

    Feeds the instructor section of the sidebar: one direct entry per run
    the instructor actually lectures, labelled with the run's title. Queried
    per request so a freshly assigned instructor shows up immediately.
    """
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    match = getattr(request, "resolver_match", None)
    slug = match.kwargs.get("slug") if match else None
    if not slug:
        return {}
    runs = list(
        CourseRun.objects.filter(
            course__slug=slug,
            instructor=user,
            status=CourseRun.Status.ACTIVE,
        ).order_by("-start_date", "title")
    )
    return {"instructor_active_runs": runs}
