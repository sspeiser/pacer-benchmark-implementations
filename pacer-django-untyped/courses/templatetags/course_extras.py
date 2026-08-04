"""Custom template filters for courses app."""

from django import template

from ..models import CourseRun

register = template.Library()


@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary by key."""
    if dictionary is None:
        return None
    return dictionary.get(key)


@register.simple_tag(takes_context=True)
def instructor_runs(context, course):
    """Return Active runs for the current user as instructor of this course."""
    request = context.get("request")
    if not request or not request.user.is_authenticated:
        return []
    return list(
        CourseRun.objects.filter(
            course=course,
            status=CourseRun.Status.ACTIVE,
            instructor=request.user,
        ).order_by("-start_date")
    )


@register.simple_tag
def run_tab_id(run):
    """Return the active_tab string for a course run overview page."""
    return f"run_{run.id}"


@register.simple_tag(takes_context=True)
def get_move_options(context, user_id, all_runs, all_enrollment_pairs, current_run_id):
    """
    Return list of (run_id, title) tuples for runs this user is NOT enrolled in,
    excluding the current run. Empty list if no options available.
    """
    options = []
    for run in all_runs:
        if run.id == current_run_id:
            continue
        if (user_id, run.id) not in all_enrollment_pairs:
            options.append((run.id, run.title))
    return options
