"""Custom template filters for courses app."""

from typing import TYPE_CHECKING

from django import template

if TYPE_CHECKING:
    from accounts.models import User
    from courses.models import CourseRun

register = template.Library()


@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.simple_tag(takes_context=True)
def instructor_runs(context, course_slug):
    """
    Get active runs where the current user is assigned as instructor.
    
    Used in sidebar to show links to each run overview for Active runs
    where the signed-in user is the instructor.
    """
    from courses.models import Course, CourseRun
    
    request = context.get("request")
    if not request or not request.user.is_authenticated:
        return []
    
    try:
        course = Course.objects.get(slug=course_slug)
        runs = CourseRun.objects.filter(
            course=course,
            status="active",
            instructor=request.user
        ).order_by("-start_date")
        return runs
    except Course.DoesNotExist:
        return []
