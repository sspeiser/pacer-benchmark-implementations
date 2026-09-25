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
def instructor_active_runs(context):
    """
    Get active course runs where the current user is the assigned instructor.
    
    Returns a list of CourseRun objects for display in the sidebar menu.
    """
    from courses.models import Course
    
    request = context.get('request')
    if not request or not hasattr(request, 'user'):
        return []
    
    user = request.user
    # Try to get the course slug from path
    path = request.path
    # Path format: /courses/<slug>/instructor/...
    parts = path.strip('/').split('/')
    if len(parts) >= 2 and parts[0] == 'courses':
        course_slug = parts[1]
        try:
            course = Course.objects.get(slug=course_slug)
            return course.course_runs.filter(
                status='active',
                instructor=user
            ).order_by('-start_date')
        except Course.DoesNotExist:
            pass
    return []
