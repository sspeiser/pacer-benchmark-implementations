"""Context processors for courses app."""


from django.db.models import Q
from django.conf import settings as django_settings


def instructor_active_runs(request):
    """Make the instructor's Active runs available to templates when course is in URL context."""
    from .models import CourseRun
    
    user = getattr(request, 'user', None)
    
    if not user or not user.is_authenticated:
        return {'active_runs_for_instructor': []}
    
    # Look for course in the request object (set by middleware or view)
    course = getattr(request, 'course', None)
    if not course:
        return {'active_runs_for_instructor': []}
    
    active_runs = list(
        CourseRun.objects.filter(
            Q(course=course) & 
            Q(status='active') & 
            Q(instructor=user)
        ).order_by('-start_date')
    )
    
    return {'active_runs_for_instructor': active_runs}
