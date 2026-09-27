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
def in_list(value, test_list):
    """Check if value is in the list/set."""
    if test_list is None:
        return False
    return value in test_list


@register.filter
def not_in_list(value, test_list):
    """Check if value is NOT in the list/set."""
    return not in_list(value, test_list)
