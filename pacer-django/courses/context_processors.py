"""
Extra template context.

Provides the signed-in instructor's Active course runs for the sidebar
menu ("one entry per Active run the signed-in user is the assigned
instructor of").
"""

from __future__ import annotations

from django.http import HttpRequest

from .models import CourseRun


def course_run_menu(request: HttpRequest) -> dict[str, list[CourseRun]]:
    """List the signed-in user's Active course runs, for the instructor menu."""
    if not request.user or not request.user.is_authenticated:
        return {}

    runs = (
        CourseRun.objects.filter(
            status=CourseRun.Status.ACTIVE, instructor=request.user
        )
        .select_related("course")
        .order_by("-start_date", "-id")
    )
    return {"instructor_runs": list(runs)}
