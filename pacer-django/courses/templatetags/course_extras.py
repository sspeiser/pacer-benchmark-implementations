"""Custom template filters for courses app."""

from __future__ import annotations

from typing import Any

from django import template

register = template.Library()


@register.filter
def get_item(dictionary: Any, key: Any) -> Any:
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.simple_tag
def active_instructor_runs(user: Any, course: Any) -> Any:
    """Active course runs of a course where user is the assigned instructor."""
    from courses.models import CourseRun

    return (
        CourseRun.objects.filter(
            course=course,
            status=CourseRun.Status.ACTIVE,
            instructor=user,
        )
        .order_by("title")
    )
