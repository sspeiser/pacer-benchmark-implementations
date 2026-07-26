"""Custom template filters for courses app."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django import template

if TYPE_CHECKING:
    from courses.models import Course, CourseRun

register = template.Library()


@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.simple_tag
def instructor_active_runs(course: Course | None, user: Any) -> list[CourseRun]:
    """Active course runs of `course` that `user` is the assigned instructor of."""
    from courses.models import CourseRun

    if course is None or not getattr(user, "is_authenticated", False):
        return []
    return list(
        CourseRun.objects.filter(
            course=course, status=CourseRun.Status.ACTIVE, instructor=user
        )
    )
