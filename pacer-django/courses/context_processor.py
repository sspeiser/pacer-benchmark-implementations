"""
Context processor for shared template context.

Provides instructor-specific data to all templates that include the sidebar.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from django.http import HttpRequest


def course_context(request: "HttpRequest") -> dict[str, object]:
    """
    Provide course-related context to all templates.
    
    For instructor users, provides a list of Active runs they teach.
    Only shows runs where the current user is the designated instructor.
    """
    result: dict[str, object] = {}
    
    if not request.user.is_authenticated:
        return result
    
    # Skip non-course pages entirely (no course sidebar)
    path_parts = request.path.split('/')
    try:
        # Only process URLs like /courses/<slug>/...
        prefix_idx = path_parts.index('courses') + 1
        if prefix_idx >= len(path_parts):
            return result
        slug = path_parts[prefix_idx]
        
        from courses.models import Course, CourseRun
        
        course = Course.objects.filter(slug=slug).first()
        if not course:
            return result
            
        result['course'] = course
        
        # Only show runs where this user is the designated instructor
        instructor_runs = list(
            CourseRun.objects.filter(
                course=course,
                status='active',
                instructor=request.user,
            ).order_by('title')
        )
        
        result['instructor_runs'] = instructor_runs
        
    except ValueError:
        # Not a /courses/<slug>/... URL
        pass
    
    return result
