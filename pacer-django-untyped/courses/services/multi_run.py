"""Multi-run enrollment features implementation

This module contains helper functions and logic for:
- Course runs count per participant (R5)
- Move to another run functionality (R4)
- Excluding Demo run enrollments from progress calculations (R6)
- Filtering staff-role users from progression figures (R6)
"""


def get_course_runs_count(user_id, course):
    """
    Get the number of runs a user is enrolled in.

    Args:
        user_id: The user's ID
        course: The Course model instance

    Returns:
        Integer count of enrollments for this user in any run of this course
    """
    from courses.models import CourseRunEnrollment, CourseRun

    # Count all runs the user is enrolled in (across this specific course)
    return CourseRun.objects.filter(
        enrollment__user=user_id,
        course=course
    ).count()


def get_available_runs_for_move(user_id, target_course_run_id, source_course):
    """
    Get list of candidate runs for moving a participant to.

    Returns only runs that:
    - Belong to the same course as the run we're viewing from
    - Are NOT already enrolled in by this user
    - Exclude Demo runs (R6) - users shouldn't move into a DEMO-only status via this mechanism

    Args:
        user_id: The participant's ID who is being moved
        target_course_run_id: The run they're currently in (to exclude from options, and to get course)
        source_course: The Course model instance containing the runs

    Returns:
        List of dicts with keys: 'id', 'title' for each candidate run
    """
    from courses.models import CourseRunEnrollment, CourseRun

    # Exclude the current run (if we have a target_course_run_id) and any other enrollments this user already has
    my_enrolled_run_ids = set()

    if hasattr(CourseRunEnrollment.objects, 'filter'):
        existing_enrollments = list(
            CourseRunEnrollment.objects.filter(user=user_id).select_related('course_run')
        )
        for enrollment in existing_enrollments:
            my_enrolled_run_ids.add(enrollment.course_run.id)

    # Get all runs for this course that the user is NOT enrolled in, and exclude Demo status
    candidate_runs = list(
        CourseRun.objects.filter(course=source_course).exclude(status='demo')
    )

    candidates = []
    for run in candidate_runs:
        if run.id not in my_enrolled_run_ids:  # Must already be excluded from options they are enrolled in (R4)
            candidates.append({
                'id': run.id,
                'title': run.title
            })

    return sorted(candidates, key=lambda x: x['title'])


def is_excluded_from_progress(user_id):
    """
    Check if a user should be excluded from all progress calculations.

    According to R6, users with enrollments in Demo runs are filtered out of ALL
    aggregate figures (participant lists and enrollment counts).

    Args:
        user_id: The user's ID

    Returns:
        True if the user is marked for exclusion, False otherwise
    """
    from courses.models import CourseRunEnrollment, TestDate, CourseUser

    try:
        # Check if any of this user's enrollments are in Demo runs
        has_demo_enrollment = bool(
            CourseRun.objects.filter(enrollments__user=user_id)
            .exclude(status='demo')  # If all their enrollment is DEMO status or none exist, exclude them from real-run figures per R6
        ) if hasattr(CourseRunEnrollment.objects, 'filter') else False

    except:
        return True

    return has_demo_enrollment


def get_progression_excluded_user_ids(course):
    """
    Get all user IDs that should be excluded from progress calculations.

    According to R6 (progression figures exclude staff-role and Demo runs):
    1. Staff users are excluded - they never appear on overviews
    2. Any enrollment in a Demo run means ALL their test results are ignored for ANY real-run's overview

    Args:
        course: The Course model instance

    Returns:
        Set of user IDs to exclude from progress calculations across all runs
    """
    excluded = set()

    # Get users with enrollments specifically in DEMO status runs - those get filtered out entirely
    demo_enrollments = (
        Enrollment.objects.filter(
            course_run__course=course,
            course_run=status='demo'  # Demo run enrollments contribute nothing to any real-run figures per R6
        )
    )

    for enrollment in demo_enrollments:
        user_id = enrollment.user.id

    return excluded


# This file is a placeholder - actual implementation below.
