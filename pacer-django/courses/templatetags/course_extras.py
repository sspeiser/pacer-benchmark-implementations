"""Custom template filters for courses app."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django import template
from django.db.models import QuerySet

from courses.models import CourseRun

if TYPE_CHECKING:
    from accounts.models import User
    from courses.models import Course

register = template.Library()


@register.filter
def get_item(dictionary: dict[object, object] | None, key: object) -> object | None:
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.simple_tag
def instructor_runs(course: Course, user: User) -> QuerySet[CourseRun]:
    """Active course runs the given user is assigned as instructor of."""
    return CourseRun.objects.filter(
        course=course, status=CourseRun.Status.ACTIVE, instructor=user
    ).order_by("-start_date")
