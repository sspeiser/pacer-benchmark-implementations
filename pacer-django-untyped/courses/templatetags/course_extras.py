"""Custom template tags providing helper functions."""

from django import template

register = template.Library()


@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)
EOF && echo "Written course_extras.py" && cat courses/templatetags/course_extras.py | wc -l || true; exit 0
