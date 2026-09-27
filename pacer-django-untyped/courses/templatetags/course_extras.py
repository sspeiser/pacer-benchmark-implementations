"""Custom template filters for courses app."""

from django import template
from courses.models import CourseRun

register = template.Library()


@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.simple_tag(takes_context=True)
def instructor_active_runs(context, course):
    """
    Get Active course runs where the current user is the assigned instructor.

    Used in the sidebar to show links to each run's overview.
    """
    request = context.get("request")
    if not request or not getattr(request.user, "is_authenticated", False):
        return []

    from courses.context import CourseContext
    ctx = context.get("ctx")
    if ctx and hasattr(ctx, "is_instructor") and ctx.is_instructor:
        return (
            CourseRun.objects.filter(
                course=course, status=CourseRun.Status.ACTIVE, instructor=request.user
            )
            .order_by("-start_date")
            .all()
        )
    return []
