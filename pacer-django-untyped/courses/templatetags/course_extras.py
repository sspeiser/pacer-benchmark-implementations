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
def instructor_active_runs(context):
    """
    Get list of Active course runs where the signed-in user is the assigned instructor.

    Used in the sidebar to show direct links to each run's overview.
    """
    request = context.get("request")
    if not request or not request.user.is_authenticated:
        return []
    course = context.get("course")
    if not course:
        return []
    ctx = context.get("ctx")
    if not ctx or not ctx.is_instructor:
        return []
    return list(
        CourseRun.objects.filter(
            course=course,
            status=CourseRun.Status.ACTIVE,
            instructor=request.user,
        ).order_by("-start_date")
    )
