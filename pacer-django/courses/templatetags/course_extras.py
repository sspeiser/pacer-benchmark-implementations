"""Custom template filters for courses app."""

from django import template

register = template.Library()


@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.simple_tag(takes_context=True)
def active_instructor_runs(context, course):
    """Return Active course runs where the current user is the assigned instructor."""
    request = context.get("request")
    if not request or not request.user.is_authenticated:
        return []
    from courses.models import CourseRun

    return (
        CourseRun.objects.filter(
            course=course,
            status="active",
            instructor=request.user,
        )
        .order_by("-start_date")
    )
