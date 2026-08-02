"""Custom template filters and tags for the courses app."""

from django import template

from courses.models import CourseRun

register = template.Library()


@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.simple_tag
def instructed_active_runs(course, user):
    """Active course runs the given user is the assigned instructor of."""
    if not user or not user.is_authenticated:
        return CourseRun.objects.none()
    return CourseRun.objects.filter(
        course=course,
        status=CourseRun.Status.ACTIVE,
        instructor=user,
    ).order_by("start_date")
