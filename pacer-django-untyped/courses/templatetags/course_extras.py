"""Custom template filters for courses app."""

from django import template

register = template.Library()


@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.simple_tag
def my_active_runs(course, user_id):
    """Active course runs of the course whose assigned instructor is the user."""
    from courses.models import CourseRun

    if course is None or user_id is None:
        return []
    return list(
        CourseRun.objects.filter(
            course=course, status=CourseRun.Status.ACTIVE, instructor_id=user_id
        ).order_by("start_date", "title")
    )
