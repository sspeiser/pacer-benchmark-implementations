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
def startswith(value, arg):
    """Check if a string starts with another string."""
    if value is None or arg is None:
        return False
    return str(value).startswith(str(arg))
