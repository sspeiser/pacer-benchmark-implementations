"""Custom template filters for courses app."""

from django import template

from ..models import CourseRun

register = template.Library()


@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.simple_tag(takes_context=True)
def active_instructor_runs(context, course):
    """Get Active runs where the current user is the assigned instructor."""
    request = context.get("request")
    if not request or not request.user.is_authenticated:
        return []
    return list(
        CourseRun.objects.filter(
            course=course,
            status=CourseRun.Status.ACTIVE,
            instructor_id=request.user.id,
        ).order_by("-start_date")
    )
