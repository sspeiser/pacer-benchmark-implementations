"""Custom template filters for courses app."""

from django import template

from courses.models import CourseRun

register = template.Library()


@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key, None)


@register.simple_tag(takes_context=True)
def active_runs_for_instructor(context, slug=None):
    """
    Get Active course runs where the current user is the assigned instructor.
    
    Args:
        context: Django template context (for accessing request.user)
        slug: Course slug to filter by
    
    Returns:
        List of CourseRun objects that are Active and assign current user as instructor.
    """
    request = context.get("request")
    if not request or not request.user.is_authenticated:
        return []

    user = request.user

    if slug:
        # Filter by course slug
        return (
            CourseRun.objects.filter(
                course__slug=slug,
                status=CourseRun.Status.ACTIVE,
                instructor=user,
            )
            .select_related("instructor")
            .order_by("-start_date")
        )

    # If no slug, return all active runs for this user across all courses
    return CourseRun.objects.filter(
        status=CourseRun.Status.ACTIVE,
        instructor=user,
    ).select_related("instructor", "course").order_by("-start_date")
