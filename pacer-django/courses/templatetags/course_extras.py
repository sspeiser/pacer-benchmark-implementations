"""Custom template filters and tags for courses app."""

from django import template
from ..models import Course, CourseUser, CourseRun

register = template.Library()


@register.inclusion_tag("partials/instructor_run_links.html", takes_context=True)
def instructor_run_links(context, course_slug):
    """
    Render navigation links for active course runs the current user instructs.
    
    Returns context data to render run titles as sidebar entries.
    Each active run the signed-in user instructs gets its own link to that run's overview.

    Usage in template:
        {% load course_extras %}
        {% instructor_run_links course.slug %}
    """
    request = context.get("request")
    if not request or not request.user.is_authenticated:
        return {"run_links": []}

    try:
        course = Course.objects.get(slug=course_slug)
        # Check if user has access as instructor (directly or via staff/superuser)
        has_access = request.user.is_staff or request.user.is_superuser
        if not has_access:
            cu = CourseUser.objects.filter(
                user=request.user, course=course, is_instructor=True
            ).first()
            has_access = cu is not None

        if has_access:
            active_runs = list(CourseRun.objects.filter(
                course=course, status="active"
            ).select_related("course").order_by("start_date"))
            # Include request so template can check active state
            return {"run_links": active_runs, "request": request}
    except Course.DoesNotExist:
        pass

    return {"run_links": [], "request": request}
