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
def instructor_course_runs(context):
    """
    Active course runs the signed-in user is the assigned instructor of.

    Used by the instructor section of the course menu. Returns an empty list
    when the context carries no course context or the user is not an
    instructor.
    """
    ctx = context.get("ctx")
    if ctx is None or not ctx.is_instructor or ctx.course is None:
        return []
    return CourseRun.objects.filter(
        course=ctx.course,
        instructor_id=ctx.user_id,
        status=CourseRun.Status.ACTIVE,
    ).order_by("title")
