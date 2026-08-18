"""Template tags for course-run related navigation."""

from __future__ import annotations

from typing import Any

from django import template

from ..models import CourseRun

register = template.Library()


@register.simple_tag(takes_context=True)
def my_active_runs(context: dict[str, Any]) -> list[CourseRun]:
    """
    Active course runs of the current course where the signed-in user is
    the assigned instructor.

    Used by the sidebar to render one menu entry per such run.
    """
    request = context.get("request")
    course = context.get("course")
    ctx = context.get("ctx")

    user = getattr(request, "user", None)
    if request is None or course is None or ctx is None:
        return []
    if not getattr(ctx, "is_instructor", False) or user is None or not user.is_authenticated:
        return []

    return list(
        CourseRun.objects.filter(
            course=course,
            status=CourseRun.Status.ACTIVE,
            instructor_id=user.id,
        ).order_by("start_date")
    )
