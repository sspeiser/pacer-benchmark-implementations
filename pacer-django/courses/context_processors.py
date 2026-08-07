"""Context processors for the courses app."""

from typing import Any

from django.http import HttpRequest

from .models import CourseRun


def instructor_active_runs(request: HttpRequest) -> dict[str, Any]:
    """
    Provide active course runs where the user is assigned as instructor.

    Returns an empty list if the user is not authenticated or not an instructor
    on any course's active runs.
    """
    if not request.user.is_authenticated:
        return {"instructor_active_runs": []}

    # Get only Active runs where this user is the instructor
    return {
        "instructor_active_runs": CourseRun.objects.filter(
            instructor=request.user,
            status=CourseRun.Status.ACTIVE,
        )
    }
