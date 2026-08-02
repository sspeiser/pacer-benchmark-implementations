"""Custom template filters and tags for courses app."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django import template

if TYPE_CHECKING:
    from django.db.models import QuerySet

    from accounts.models import User
    from courses.models import Course, CourseRun

register = template.Library()


@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.simple_tag
def get_instructor_active_runs(course: Course | None, user: User | None) -> QuerySet[CourseRun]:
    """Active course runs assigned to an instructor, for the sidebar menu."""
    from courses.models import CourseRun

    if course is None or user is None or not user.is_authenticated:
        return CourseRun.objects.none()
    return CourseRun.objects.filter(
        course=course,
        status=CourseRun.RunStatus.ACTIVE,
        instructor=user,
    )
