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
def instructor_active_runs(context, course):
    """Return Active course runs the current user instructs for the given course."""
    request = context["request"]
    if not request.user.is_authenticated:
        return []
    return CourseRun.objects.filter(
        course=course,
        instructor=request.user,
        status=CourseRun.Status.ACTIVE,
    ).order_by("title")
