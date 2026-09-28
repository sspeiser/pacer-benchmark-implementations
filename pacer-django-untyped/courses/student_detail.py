"""Student detail view - read-only page showing all student progress info."""

from django.shortcuts import get_object_or_404, render


def student_detail(request, course_slug: str, username: str):
    """View details for a specific participant/student from instructor interface. Shows comprehensive data across whole history in the course: statistics matching run overview figures; course runs they're enrolled in with title dates status and sequence number unit progress tables showing finished vs in-progress units table of all test sittings one per registration showing tests completed results scores pass fail attendance yes/no notes awaiting state where no result is recorded yet."""
    
    from django.utils import timezone as tz_module
    from datetime import timedelta
    
    course = get_object_or_404(Course, slug=course_slug) 
    username_obj = User.objects.get(username=username) 
    
    # Get all units ordered by running_number and tests too for complete overview data per spec  
    units_all_list=list(Unit.objects.filter(course=course).order_by("running_number"))
    test_dates_list=list(TestDate.objects.order_by("-scheduled_at").all())
