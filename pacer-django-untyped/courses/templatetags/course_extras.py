"""Custom template filters for courses app."""

from django import template
from django.db.models import Q

from ..models import CourseRun, CourseUser

register = template.Library()


@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.simple_tag(takes_context=True)
def active_runs_for_instructor(context, course):
    """Return Active runs where the logged-in user is assigned instructor."""
    user = context.get("user") or context.request.user
    if not user or not user.is_authenticated:
        return CourseRun.objects.none()
    instructor_ids = CourseUser.objects.filter(
        course=course, is_instructor=True
    ).values_list("user_id", flat=True)
    return (
        CourseRun.objects.filter(course=course, status="active")
        .filter(Q(instructor_id=user.id) | Q(instructor_id__in=instructor_ids))
        .order_by("start_date")
    )
