"""Context processors for the courses app."""

from __future__ import annotations

import re
from typing import Any

from django.http import HttpRequest


def active_instructor_runs(request: HttpRequest) -> dict[str, Any]:
    """Provide active course runs where the user is the assigned instructor.

    Used by the sidebar to show per-run navigation entries.
    Also detects which course run (if any) is currently being viewed
    so the sidebar can highlight the correct entry.
    """
    result: dict[str, Any] = {"active_instructor_runs": [], "active_course_run_id": None}

    if not request.user.is_authenticated or getattr(request.user, "is_anonymous", False):
        return result

    from .models import CourseRun

    result["active_instructor_runs"] = list(
        CourseRun.objects.filter(
            instructor=request.user, status=CourseRun.Status.ACTIVE
        ).order_by("-start_date")
    )

    # Detect which course run (if any) is currently being viewed from the URL path
    # Expected patterns: /<slug>/instructor/courseruns/<id>/overview/
    #                    /<slug>/instructor/courseruns/<id>/testdates/
    #                    /<slug>/instructor/courseruns/<id>/schedule/
    #                    /<slug>/instructor/courseruns/<id>/enrollments/
    path = getattr(request, "path", "") or ""
    match = re.search(r"/courseruns/(\d+)", path)
    if match:
        result["active_course_run_id"] = int(match.group(1))

    return result
