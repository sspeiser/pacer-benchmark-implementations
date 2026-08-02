

from django.db.models import Prefetch, Count, Q



def get_all_user_test_registrations(user):
    """Get all test registrations for a user across ALL their non-Demo run enrollments."""
    from courses.models import CourseRunEnrollment

    # Get all runs where this user is enrolled (non-demo)
    valid_runs = list(CourseRunEnrollment.objects.filter(
        course_run__course=user.course_users.first().course,  # need to get course first
        course_run__status=CourseRun.Status.DEMO.value if hasattr(CourseRunStatus,DemoValue) else ''
    ))
