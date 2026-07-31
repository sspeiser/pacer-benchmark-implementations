"""
Template context processors for the courses app.

Provides shared template variables via Django's RequestContext mechanism.
"""


def course_runs(request):
    """
    Provide active runs for the instructor sidebar menu.

    When a course is available in template context and the user is an instructor,
    returns all Active-run CourseRuns where the signed-in user is the assigned
    instructor — these become per-run entries in the instructor section of the
    left-hand navigation.
    """
    from courses.models import CourseRun

    # Get course from the decorator (set by @with_course_context)
    course = getattr(request, 'course', None)
    if not course:
        return {'active_runs': []}

    user = request.user
    if not user.is_authenticated:
        return {'active_runs': []}

    # Staff users see all active runs as instructor for their courses
    if user.is_staff:
        runs = CourseRun.objects.filter(
            course=course,
            status=CourseRun.Status.ACTIVE,
        ).order_by('title')
        return {'active_runs': list(runs)}

    # For non-staff instructors, only show runs where they are the instructor
    from courses.models import CourseUser

    is_instructor = (
        CourseUser.objects.filter(
            user=user, course=course, is_instructor=True
        ).exists()
    )
    if not is_instructor:
        return {'active_runs': []}

    runs = CourseRun.objects.filter(
        course=course,
        status=CourseRun.Status.ACTIVE,
        instructor=user,
    ).order_by('title')

    return {'active_runs': list(runs)}
