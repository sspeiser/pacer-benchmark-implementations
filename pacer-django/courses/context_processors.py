"""Context processors for the courses app."""

from __future__ import annotations

from typing import Any


def instructor_active_runs(request) -> dict[str, list]:
    """
    Provide active course runs assigned to the signed-in instructor.

    Used by sidebar template to show links to each Active run's overview page.

    Returns empty list for non-authenticated users or non-instructors.
    """
    result = []
    
    if not hasattr(request, "user") or not request.user.is_authenticated:
        return {"instructor_active_runs": result}

    from .models import CourseRun
    
    # Get active runs where user is the assigned instructor
    result = list(
        CourseRun.objects.filter(
            instructor=request.user,
            status=CourseRun.Status.ACTIVE,
        ).order_by("id")
    )

    return {"instructor_active_runs": result}
