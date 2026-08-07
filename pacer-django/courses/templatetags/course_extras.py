"""Custom template filters for courses app."""

from django import template

register = template.Library()


@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.filter(takes_context=True)
def active_run_class(context, run_id):
    """Check if the current active_tab matches this run's id."""
    active_tab = context.get('active_tab', '')
    expected = f'courserun_{run_id}'
    return 'active' if active_tab == expected else ''
