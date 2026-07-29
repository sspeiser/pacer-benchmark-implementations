"""
Service for managing test registrations.

Handles operations like adding walk-in registrations, changing registration tests,
and finding the next not-yet-passed test for a participant.
"""


from django.db.models import Prefetch

from ..models import Test, TestRegistration, TestResult


def get_next_not_yet_passed_test(course, user):
    """
    Get the participant's next not-yet-passed test.

    A test is considered "passed" if the user has attended it and been graded
    as having passed. Returns the lowest-numbered test for which they have no
    passing result.

    Args:
        course: The Course object
        user: The User object

    Returns:
        Test object or None if participant has passed all tests
    """
    tests = course.tests.all().order_by('running_number')

    for test in tests:
        registration = test.registrations.filter(user=user).first()
        if registration:
            result = getattr(registration, 'result', None)
            if result and result.attended and result.passed:
                # This test was passed, continue to next
                continue
        # This test was not passed (or doesn't exist), return it
        return test

    return None


def add_walk_in_registration(course, user, test_date, test):
    """
    Register a walk-in participant for a test on a specific date.

    Args:
        course: The Course object
        user: The User object to register
        test_date: The TestDate object
        test: The Test object

    Returns:
        Tuple of (TestRegistration or None, error_message or None)
        If successful, returns (registration, None)
        If duplicate, returns (None, error_message)
    """
    unique_together_check = TestRegistration.objects.filter(
        user=user,
        test=test,
        test_date=test_date
    ).exists()

    if unique_together_check:
        return None, f"{user.username} is already registered for {test.title} on this date."

    registration = TestRegistration.objects.create(
        user=user,
        test=test,
        test_date=test_date
    )
    return registration, None


def change_registration_test(registration, new_test):
    """
    Change which test a registration is for (on the same date).

    Args:
        registration: The TestRegistration object
        new_test: The Test object to change to

    Returns:
        Tuple of (success, error_message)
        If successful, returns (True, None)
        If duplicate, returns (False, error_message)
    """
    if registration.test == new_test:
        return True, None

    duplicate_check = TestRegistration.objects.filter(
        user=registration.user,
        test=new_test,
        test_date=registration.test_date
    ).exists()

    if duplicate_check:
        return False, f"{registration.user.username} is already registered for {new_test.title} on this date."

    registration.test = new_test
    registration.save()
    return True, None
