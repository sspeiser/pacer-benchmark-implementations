"""Custom template filters and tags for courses app."""

from django import template

register = template.Library()


@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.simple_tag(takes_context=True)
def instructor_active_runs(context):
    """Get active course runs for which the current user is the assigned instructor.
    
    Template usage: {% instructor_active_runs %}
    """
    from ..models import CourseRun
    
    request = context.request
    if not request.user.is_authenticated:
        return []
    
    # Only query if we have a course to filter by
    course = context.get('course')
    if not course:
        return []
    
    return list(
        CourseRun.objects.filter(
            course=course,
            status='active',
            instructor=request.user
        ).order_by('-start_date')
    )
