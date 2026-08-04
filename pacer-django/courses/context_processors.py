"""
Context processors for the courses app.
"""

from __future__ import annotations

from django.http import HttpRequest

from .models import CourseRun


def instructor_runs(request: HttpRequest) -> dict[str, list[CourseRun]]:
    """
    Provide the list of Active course runs where the logged-in user is the
    assigned instructor, for use in the sidebar navigation.
    """
    if not request.user.is_authenticated:
        return {}

    runs = CourseRun.objects.filter(
        status=CourseRun.Status.ACTIVE,
        instructor=request.user,
    ).order_by("-start_date")

    return {"instructor_runs": list(runs)}
