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
def active_instructor_runs(context):
    """Return Active course runs assigned to the current user as instructor.

    Used in the sidebar to display per-run navigation entries.
    """
    request = context.get("request")
    course = context.get("course")
    ctx = context.get("ctx")

    if not all([request, course, ctx]):
        return []

    user = request.user
    if not ctx.is_instructor:
        return []

    return (
        CourseRun.objects.filter(
            course=course,
            instructor_id=user.id,
            status__in=[CourseRun.Status.ACTIVE, CourseRun.Status.PLANNED],
        )
        .order_by("start_date")
    )
