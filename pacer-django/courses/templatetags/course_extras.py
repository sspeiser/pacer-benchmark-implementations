"""Custom template filters for courses app."""

from typing import Any

from django import template
from django.db.models import QuerySet

register = template.Library()


@register.filter
def get_item(dictionary: Any, key: Any) -> Any:
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.simple_tag
def instructor_active_runs(course: Any, user: Any) -> QuerySet[Any]:
    """
    Active course runs the given user is the assigned instructor of.

    Used by the instructor menu to offer a direct entry to each run the
    signed-in user lectures, labelled with the run's title.
    """
    from courses.models import CourseRun

    if not user.is_authenticated:
        return CourseRun.objects.none()
    return CourseRun.objects.filter(
        course=course, status=CourseRun.Status.ACTIVE, instructor=user
    ).order_by("-start_date")
