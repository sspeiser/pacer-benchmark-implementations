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
def run_tab_key(run_id):
    """Generate the active_tab key for a course run overview."""
    return f"course_run_{run_id}"
