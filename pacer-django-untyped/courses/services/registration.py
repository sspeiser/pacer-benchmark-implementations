"""
Services for test registration management.
"""

from django.contrib.auth import get_user_model


class RegistrationService:
    """Service for managing test registrations."""

    def __init__(self, course):
        self.course = course

    def get_next_not_yet_passed_test(self, user):
        """
        Get the next not-yet-passed test for a participant.

        A test counts as "passed" if there's a recorded result where the
        participant attended AND was graded as having passed (passed=True).

        Returns the lowest-numbered test for which no such passing result
        exists, or None if all tests are passed.
        """
        from courses.models import Test, TestResult

        course_tests = list(
            Test.objects.filter(course=self.course)
            .order_by("running_number")
        )

        if not course_tests:
            return None

        for test in course_tests:
            # Check if this test has been passed
            passed = self._has_passing_result(user, test)
            if not passed:
                return test

        return None

    def _has_passing_result(self, user, test):
        """
        Check if the user has a passing result for a test.

        A passing result requires attendance AND a pass grade.
        """
        from courses.models import TestRegistration, CourseRun

        # Get all registrations for this test where result exists
        registrations = TestRegistration.objects.filter(
            user=user, test=test
        ).exclude(test_date__course_run__status=CourseRun.Status.DEMO)

        for reg in registrations:
            try:
                result = reg.result
                if result and result.attended and result.passed is True:
                    return True
            except Exception:
                pass

        return False


def add_test_date_registration(user_id, test_id, test_date_id):
    """
    Add a registration for a user at a specific test date.

    Returns (registration, error_message). On success, error is None.
    On failure, registration is None and error describes the issue.
    """
    from courses.models import TestRegistration

    User = get_user_model()
    user = User.objects.get(pk=user_id)

    # Check for duplicate
    exists = TestRegistration.objects.filter(
        user=user, test_id=test_id, test_date_id=test_date_id
    ).exists()

    if exists:
        return None, f"{user.username} is already registered for this test on this date."

    reg = TestRegistration.objects.create(
        user=user, test_id=test_id, test_date_id=test_date_id
    )
    return reg, None


def change_registration_test(registration_id, new_test_id):
    """
    Change which test a registration is for.

    Returns (registration, error_message). On success, error is None.
    On failure, registration is None and error describes the issue.
    """
    from courses.models import TestRegistration

    reg = TestRegistration.objects.get(pk=registration_id)

    # Check if changing to same test
    if reg.test_id == new_test_id:
        return reg, None

    # Check for duplicate (user already registered for this test on this date)
    exists = TestRegistration.objects.filter(
        user=reg.user, test_id=new_test_id, test_date=reg.test_date
    ).exclude(pk=reg.pk).exists()

    if exists:
        return None, f"{reg.user.username} is already registered for this test on this date."

    reg.test_id = new_test_id
    reg.save()
    return reg, None
