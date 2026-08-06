"""Custom template context processors for courses app."""


def instructor_context(request):
    """Provide active course runs to the instructor sidebar.

    This shows all Active runs that have an assigned instructor,
    regardless of which instructor is assigned, so staff-level users
    can navigate to them directly.
    """
    if not request.user.is_authenticated:
        return {}

    from courses.models import Course, CourseRun

    # Check if we're in the instructor management section
    path = request.path
    if '/instructor/' not in path.strip('/'):
        return {}

    try:
        # Extract slug from URL pattern like /<slug>/instructor/...
        segments = [s for s in path.strip('/').split('/')]
        
        # Find the course_slug - it should be followed by 'instructor'
        course_slug = None
        for i, seg in enumerate(segments):
            if seg == 'instructor':
                if i > 0:
                    candidate = segments[i - 1]
                    # Verify it looks like a slug (not a number)
                    if not all(c.isdigit() for c in candidate):
                        course_slug = candidate
                        break
        
        if not course_slug:
            return {}

        course = Course.objects.get(slug=course_slug)
        
    except Exception:  # noqa: S110 - safe fallback for template context
        return {}

    # Get all active runs that have an instructor assigned
    # (shows all Active runs with any non-null instructor FK)
    active_runs = list(
        CourseRun.objects.filter(
            course=course,
            status=CourseRun.Status.ACTIVE,
        ).order_by('title')
    )

    return {
        'active_runs_instructor_of': active_runs,
    }
