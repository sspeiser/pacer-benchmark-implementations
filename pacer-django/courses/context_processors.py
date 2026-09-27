"""
Custom template context processors for courses app.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.http import HttpRequest

if TYPE_CHECKING:
    pass


def instructor_active_runs_processor(request: HttpRequest) -> dict[str, Any]:
    """
    Context processor that provides active runs assigned to the current user
    as instructor, for use in sidebar navigation.

    Only populates data when:
    - User is authenticated
    - Course context (course slug) is available in request
    
    Returns empty dict otherwise to avoid unnecessary DB queries.
    """
    if not request.user.is_authenticated:
        return {}
    
    # Check if course context is available on request
    course = getattr(request, '_course_context_course', None)
    if course is None:
        return {}
    
    from .models import CourseRun
    
    runs = list(CourseRun.objects.filter(
        course=course,
        instructor=request.user,
        status=CourseRun.Status.ACTIVE,
    ).order_by("-start_date"))
    
    return {"instructor_active_runs": runs}
