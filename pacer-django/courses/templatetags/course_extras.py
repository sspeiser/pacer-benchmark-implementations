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
def active_course_runs(context, course):
    """Return active course runs for the sidebar."""
    if not course:
        return []
    return course.course_runs.filter(status="active")
