"""Custom template filters for courses app."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django import template
from django.db.models import QuerySet

if TYPE_CHECKING:
    from accounts.models import User
    from courses.models import Course

register = template.Library()


@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.simple_tag
def instructor_active_runs(course: Course | None, user: User) -> QuerySet[Any]:
    """Active course runs the given user is the assigned instructor of."""
    from courses.models import CourseRun

    if course is None or not getattr(user, "is_authenticated", False):
        return CourseRun.objects.none()
    return CourseRun.objects.filter(
        course=course, status=CourseRun.Status.ACTIVE, instructor=user
    )
