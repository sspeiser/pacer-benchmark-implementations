"""Context processors for courses app."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from django.http import HttpRequest


def instructor_course_runs(request: HttpRequest) -> dict[str, list]:
    """
    Add instructor course runs to template context.

    Provides a list of active course runs the current user is assigned as instructor.
    Only includes runs where status='active'.
    """
    if not request.user.is_authenticated:
        return {"instructor_course_runs": []}

    # Import here to avoid circular imports
    from courses.models import CourseRun

    runs = CourseRun.objects.filter(
        instructor=request.user,
        status="active",
    ).order_by("title")

    return {"instructor_course_runs": list(runs)}