from __future__ import annotations

from typing import Any

from django.http import HttpRequest

from .models import CourseRun


def instructor_course_runs(request: HttpRequest) -> dict[str, Any]:
    """Provide the current instructor's active runs for the course sidebar."""
    slug = getattr(request.resolver_match, "kwargs", {}).get("slug")
    if not slug or not request.user.is_authenticated:
        return {"instructor_course_runs": []}
    return {
        "instructor_course_runs": CourseRun.objects.filter(
            course__slug=slug,
            instructor=request.user,
            status=CourseRun.Status.ACTIVE,
        ).order_by("-start_date")
    }
