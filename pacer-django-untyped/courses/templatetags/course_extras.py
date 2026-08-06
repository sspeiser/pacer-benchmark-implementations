"""Custom template filters for courses app."""

from django import template
from django.db.models import Q

register = template.Library()


@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


def active_runs_for_instructor(context):
    """Return the Active course runs assigned to the logged-in user for the current course."""
    request = context.get('request')
    user = getattr(request, 'user', None) if request else None
    
    if not user or not user.is_authenticated:
        return {'active_runs_for_instructor': []}
    
    # Only care if we have a course context
    course = context.get('course')
    if not course:
        return {'active_runs_for_instructor': []}
    
    from ..models import CourseRun
    
    active_runs = list(
        CourseRun.objects.filter(
            Q(course=course) & 
            Q(status='active') & 
            Q(instructor=user)
        ).order_by('-start_date')
    )
    
    return {'active_runs_for_instructor': active_runs}
