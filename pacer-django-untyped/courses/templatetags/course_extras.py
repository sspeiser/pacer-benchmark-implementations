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
def percent(value):
    """Format a percentage value, trimming trailing zeros (75.00 -> "75")."""
    if value is None:
        return ""
    text = str(value).rstrip("0").rstrip(".")
    if not text:
        return "0"
    return text
