"""
Template context processors for the courses app.
"""


def active_instructor_runs(request):
    """
    Provide a list of Active course runs where the current user is the assigned instructor.
    
    This list is added to every template that includes the sidebar when there
    is an authenticated, non-anonymous user.  The sidebar for instructors only
    cares about runs whose status is ACTIVE.
    """
    if not hasattr(request, 'user') or not request.user.is_authenticated:
        return {'active_instructor_runs': []}

    from .models import CourseRun

    return {
        'active_instructor_runs': list(
            CourseRun.objects.filter(
                status=CourseRun.Status.ACTIVE,
                instructor=request.user,
            ).order_by('title')
        ),
    }


