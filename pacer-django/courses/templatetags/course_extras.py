"""Custom template filters and tags for courses app."""

from __future__ import annotations

from typing import Any

from django import template

from ..models import CourseRun

register = template.Library()


@register.filter
def get_item(dictionary: dict[str, Any] | None, key: Any) -> Any:
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.simple_tag
def active_instructed_runs(ctx: Any) -> list[CourseRun]:
    """
    Active runs the current user is the assigned instructor of, for the
    course in the given CourseContext. Used for the instructor menu.
    """
    course = getattr(ctx, "course", None)
    user_id = getattr(ctx, "user_id", None)
    if course is None or user_id is None:
        return []
    return list(
        CourseRun.objects.filter(
            course=course, instructor_id=user_id, status=CourseRun.Status.ACTIVE
        ).order_by("start_date")
    )
