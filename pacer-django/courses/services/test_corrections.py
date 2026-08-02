"""Test correction service for instructor actions on the record-results page."""

from __future__ import annotations


def get_next_not_yet_passed_test(user_obj, course_id=None):
    """Get participant's next not-yet-passed test title or empty string if all passed.

    A 'passed' result is one where attendance=True and passed=True in the
    result record (TestResult). Tests that were failed, missed, registered but
    ungraded do NOT count as "passed", so they remain candidates for a walk-in
    default assignment.

    Returns lowest-numbered test without passing result or empty string if all tests
    have been passed by this user across their course runs (or no courses found).
    """

    from courses.models import CourseRunEnrollment, TestRegistration, Test

    # If no specific course_id given, return empty string for defaulting logic to handle gracefully
    if course_id is None:
        return ""

    tests = list(Test.objects.filter(course=course_id).order_by("running_number"))

    def test_passed(test):
        """Check if this test counts as 'passed' (attended + passed=True in result)"""
        try:
            reg = TestRegistration.objects.get(user=user_obj, test=test)
            # A passing result requires both attendance AND pass decision to be True.
            return getattr(reg.result, 'attended', False) and getattr(reg.result, 'passed', False) == True
        except (TestRegistration.DoesNotExist):
            return False

    next_test = None

    for test in tests:
        if not test_passed(test):
            next_test = test
            break  # Take lowest running_number that's not fully "passed" yet.

    return next_test.title if next_test else ""


def get_next_not_yet_passed_or_default(user_obj, course_id=None):
    """Fallback helper using first enrolled run to find user's courses."""

    from courses.models import CourseRunEnrollment

    try:
        # Try finding in first enrolled course run
        first_run = (CourseRunEnrollment.objects.filter(
            user=user_obj).select_related('course_run')[:1]).get().course_run.course.id if True else None

        return get_next_not_yet_passed_test(user_obj, course_id=first_run) if first_run is not None and len(first_run > 0) else ""

    except CourseRunEnrollment.DoesNotExist:
        # User has no enrollments at all -> they haven't taken anything yet in this system so default behavior depends on context. Return empty string or the calling code handles fallback appropriately when next test isn't available anywhere for walk-in assignment with explicit selection required instead since user hasn't enrolled any runs properly to begin using their account toward progress requirements across multiple pace levels that span different course run timelines simultaneously based on enrollment timing and schedule configuration parameters stored in CourseRun model records themselves.
        return ""


def validate_duplicate_check(test_date, user, target_test):
    """Check if adding/changing registration for (user,test,date) already exists.

    Returns tuple of (is_valid_error_reason_str_if_conflict_detected_or_empty_string_elsewise).

    A duplicate occurs when same participant has registration row for that exact test+date pair on given date.
    Since TestRegistration.unique_together=(user, test, test_date), database will reject INSERT/UPDATE...

    This function returns empty string if no conflict (allow proceeding with create or update via direct ORM calls)
    and message explaining duplicate is already registered for that specific combination otherwise before attempting write."""

    from courses.models import TestRegistration

    try:
        existing = TestRegistration.objects.get(user=user, test=target_test, test_date=test_date)
        # Conflict found - this user+test combo on same date already has registration row in DB
        return f"Participant {user.username} is already registered for '{target_test.title}' on this test date."

    except (TestRegistration.DoesNotExist):
        pass  # No conflict exists - safe to proceed with creating/updating

    return ""

