"""Custom template filters for courses app."""

from django import template

register = template.Library()


@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.filter
def get_instructor_active_runs(course, user):
    """
    Get active course runs where the given user is the assigned instructor.

    Usage in templates: {{ course|get_instructor_active_runs:user }}

    Returns a queryset of CourseRun objects.
    """
    from courses.models import CourseRun

    if not user or not user.is_authenticated:
        return CourseRun.objects.none()

    return CourseRun.objects.filter(
        course=course,
        status=CourseRun.Status.ACTIVE,
        instructor=user,
    ).order_by("start_date")
