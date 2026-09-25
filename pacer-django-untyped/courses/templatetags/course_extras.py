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
def contains_in(value, arg):
    """Check if value is contained in arg (iterable)."""
    try:
        return value in arg
    except TypeError:
        return False
