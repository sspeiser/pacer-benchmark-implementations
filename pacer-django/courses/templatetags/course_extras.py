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
def instructor_active_runs(context):
    """Return Active runs where the signed-in user is the assigned instructor."""
    ctx = context.get("ctx")
    if not ctx or not ctx.is_instructor or not ctx.course:
        return []
    from courses.models import CourseRun

    return CourseRun.objects.filter(
        course=ctx.course,
        status=CourseRun.Status.ACTIVE,
        instructor=context["request"].user,
    )
