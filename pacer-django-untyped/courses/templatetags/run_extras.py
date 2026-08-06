"""Custom template tags for course run-related functionality."""

from django import template

register = template.Library()


@register.inclusion_tag("partials/instructor_run_links.html", takes_context=True)
def instructor_run_links(context):
    """
    Render links to each Active run of the current course.
    
    Shows all Active course runs - for any instructor of the course, these
    are the runs they manage. The sidebar already guards with {{% if ctx.is_instructor %}}.
    """
    request = context.get("request")
    course = context.get("course")
    ctx = context.get("ctx")
    
    if not request or not request.user.is_authenticated:
        return {"instructor_active_runs": []}
    
    from courses.models import CourseRun
    
    # Only show run links when we have a course and the user is an instructor
    if course and ctx and ctx.is_instructor:
        runs = list(CourseRun.objects.filter(
            course=course,
            status=CourseRun.Status.ACTIVE,
        ).order_by("-start_date"))
    else:
        runs = []
    
    return {"instructor_active_runs": runs}

