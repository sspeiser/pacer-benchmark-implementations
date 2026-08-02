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
def instructor_runs(context, course):
    """Return Active runs for the current user as instructor of this course."""
    request = context.get("request")
    if not request or not request.user.is_authenticated:
        return []
    return list(
        CourseRun.objects.filter(
            course=course,
            status=CourseRun.Status.ACTIVE,
            instructor=request.user,
        ).order_by("-start_date")
    )


@register.simple_tag
def run_tab_id(run):
    """Return the active_tab string for a course run overview page."""
    return f"run_{run.id}"
