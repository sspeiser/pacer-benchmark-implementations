"""Template context processors for the courses app."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .models import CourseRun

if TYPE_CHECKING:
    from django.http import HttpRequest


def instructor_active_runs(request: HttpRequest) -> dict[str, Any]:
    """
    Provide the active runs the signed-in user is the assigned instructor of.

    Used by the course sidebar to offer a direct menu entry per active run the
    current instructor lectures. Scoped to the course in the current URL.
    """
    match = getattr(request, "resolver_match", None)
    user = getattr(request, "user", None)

    if match is None or user is None or not user.is_authenticated:
        return {}

    slug = match.kwargs.get("slug")
    if not slug:
        return {}

    runs = CourseRun.objects.filter(
        course__slug=slug,
        instructor=user,
        status=CourseRun.Status.ACTIVE,
    ).order_by("-start_date")

    return {"instructor_active_runs": runs}
