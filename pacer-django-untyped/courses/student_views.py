"""Instructor student detail views."""


from django.contrib import messages
from django.db.models import Prefetch, Max
from django.utils import timezone
from django.shortcuts import get_object_or_404

from courses.instructor_views import with_course_context as _with_course_context
import accounts.decorators


@login_required
@_with_course_context()
def student_detail(request, user_id):
    """Detail page for a single participant/student.

    Shows: statistics aggregated over all runs they're enrolled in; 
    course run enrollments with titles/dates/sequence and status;  
    unit progress (finished vs in-progress); test history per registration.
    
    Read-only - no modifications possible from this view.
    """
    # Ensure we have a CourseContext for instructor access
    user = request.user
    if not hasattr(request, 'ctx'):
        return render(
            request, 
            "templates/error.html", 
            {"message": "No course context available."}
        )

    from courses.models import (
        UserAccount as AccountModel,  # Need to check where users live actually - probably django built-ins!
        CourseRunEnrollment, UnitProgress, TestRegistration, TestResult, TestDate, Test
    )   
    account = get_object_or_404(AccountModel.objects.filter(user=user), courses__id=1)


