"""Context processors for the courses app."""


from django.urls import resolve


def course_context(request):
    """
    Add course-specific context to all templates.

    When on a course page (detected via URL), adds:
    - instructor_assigned_active_runs: active runs assigned to current user as instructor
    """
    from .models import Course, CourseRun, CourseUser

    # Always define this to ensure sidebar template doesn't fail
    context = {
        'instructor_assigned_active_runs': [],
        'current_run_id': None,
    }

    try:
        match = resolve(request.path)
        # Check if this is a course-related view by looking at kwargs
        if hasattr(match, 'kwargs') and 'slug' in match.kwargs:
            slug = match.kwargs['slug']
            try:
                course = Course.objects.get(slug=slug)
                context['course_context_slug'] = slug
                # Check if user is instructor and get their active runs
                if request.user.is_authenticated:
                    # Staff/superuser see all active runs of the course
                    if request.user.is_staff or request.user.is_superuser:
                        context['instructor_assigned_active_runs'] = CourseRun.objects.filter(
                            course=course, status=CourseRun.Status.ACTIVE
                        )
                    else:
                        # Non-staff: only show if they're an instructor of this course
                        try:
                            CourseUser.objects.get(
                                user=request.user, course=course, is_instructor=True
                            )
                            context['instructor_assigned_active_runs'] = (
                                CourseRun.objects.filter(
                                    course=course,
                                    instructor=request.user,
                                    status=CourseRun.Status.ACTIVE
                                )
                            )
                        except CourseUser.DoesNotExist:
                            pass  # User is not an instructor of this course

                # If we're on a run-specific page, set current_run_id
                if 'course_run_id' in match.kwargs:
                    context['current_run_id'] = int(match.kwargs['course_run_id'])

            except Course.DoesNotExist:
                pass
    except Exception:
        # If resolution fails for any reason, return the default empty context
        pass

    return context
