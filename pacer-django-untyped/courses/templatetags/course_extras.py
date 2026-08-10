"""Custom template filters for courses app."""

from django import template

from courses.models import CourseRun

register = template.Library()


@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.simple_tag
def instructor_course_runs(course, user):
    """
    Active course runs the given user is the assigned instructor of.

    Used by the sidebar to give instructors a direct entry to each run
    they lecture.
    """
    if course is None or not user.is_authenticated:
        return CourseRun.objects.none()
    return CourseRun.objects.filter(
        course=course, instructor=user, status=CourseRun.Status.ACTIVE
    ).order_by("title")
