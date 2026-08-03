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
def my_active_runs(context):
    """Get Active course runs where the current user is the assigned instructor."""
    ctx = context.get("ctx")
    course = context.get("course")
    if not ctx or not course:
        return []
    from courses.models import CourseRun

    return (
        CourseRun.objects.filter(
            course=course,
            status=CourseRun.Status.ACTIVE,
            instructor_id=ctx.user_id,
        )
        .order_by("-start_date")
    )


@register.simple_tag(takes_context=True)
def is_run_active(context, run_id):
    """Check if the current page belongs to a specific course run."""
    request = context.get("request")
    if not request:
        return False
    path = getattr(request, "path", "")
    try:
        return f"/courseruns/{run_id}/" in path
    except (TypeError, ValueError):
        return False
