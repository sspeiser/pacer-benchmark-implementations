"""
Template context processors for the courses app.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .models import CourseRun

if TYPE_CHECKING:
    from django.http import HttpRequest


def instructor_sidebar_runs(request: HttpRequest) -> dict[str, Any]:
    """
    Provide the Active runs the signed-in user is the assigned instructor of,
    for the current course, so the sidebar can offer a direct entry to each.
    """
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}

    match = request.resolver_match
    if match is None:
        return {}

    slug = match.kwargs.get("slug")
    if not slug:
        return {}

    runs = list(
        CourseRun.objects.filter(
            course__slug=slug,
            status=CourseRun.Status.ACTIVE,
            instructor=user,
        ).order_by("-start_date", "title")
    )

    return {"sidebar_instructor_runs": runs}
