"""Custom template filters for courses app."""

from typing import Any

from django import template

from courses.models import Course, CourseRun

register = template.Library()


@register.filter
def get_item(dictionary: dict[str, Any] | None, key: str) -> Any:
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.simple_tag
def instructor_active_runs(course: Course | None, user: Any) -> list[CourseRun]:
    """Active runs for which the given user is the assigned instructor."""
    if course is None or user is None or not user.is_authenticated:
        return []
    return list(
        CourseRun.objects.filter(
            course=course,
            instructor=user,
            status=CourseRun.Status.ACTIVE,
        ).order_by("-start_date")
    )
