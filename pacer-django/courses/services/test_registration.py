"""
Service for managing test registrations, including corrections and walk-ins.

This module provides functions for:
- Finding a participant's next not-yet-passed test
- Adding a walk-in registration
- Changing a registration's test
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from accounts.models import User
    from courses.models import Course, Test, TestDate, TestRegistration


def get_next_not_yet_passed_test(user: User, course: Course) -> Test | None:
    """
    Get a participant's next not-yet-passed test.

    A passing result requires:
    - The registration to exist
    - A result to be recorded
    - The result to have attended=True and passed=True

    Returns the lowest-numbered test for which the participant does not have
    a passing result. If they have a passing result for every test, returns None.

    Args:
        user: The participant
        course: The course

    Returns:
        Test object or None if no next not-yet-passed test
    """
    from courses.models import Test, TestRegistration

    # Get all tests in order
    tests = Test.objects.filter(course=course).order_by("running_number")

    for test in tests:
        # Check if user has a passing result for this test
        reg = TestRegistration.objects.filter(user=user, test=test).select_related("result").first()

        # Test is not-yet-passed if:
        # - No registration exists, OR
        # - Registration exists but has no result, OR
        # - Registration has result but it's not a passing result
        is_passed = reg and reg.result and reg.result.attended and reg.result.passed

        if not is_passed:
            return test

    return None


def add_walk_in_registration(
    user: User, test: Test, test_date: TestDate
) -> tuple[TestRegistration, str | None]:
    """
    Add a walk-in registration for a participant.

    Creates a TestRegistration without a TestResult. Returns the registration
    and any error message if a duplicate was encountered.

    Args:
        user: The participant
        test: The test to register for
        test_date: The test date

    Returns:
        Tuple of (TestRegistration, error_message)
        error_message is None on success, or a string explaining the conflict
    """
    from courses.models import TestRegistration

    # Check for duplicate
    existing = TestRegistration.objects.filter(
        user=user, test=test, test_date=test_date
    ).first()

    if existing:
        return (
            existing,
            f"{user.username} is already registered for {test.title}.",
        )

    # Create the registration
    reg = TestRegistration.objects.create(user=user, test=test, test_date=test_date)
    return reg, None


def change_registration_test(
    registration: TestRegistration, new_test: Test
) -> tuple[bool, str | None]:
    """
    Change a registration to a different test on the same date.

    The registration's test_date stays the same. All recorded data (attendance,
    score, pass/fail, notes) is preserved. Returns success and any error message.

    Args:
        registration: The TestRegistration to change
        new_test: The new test

    Returns:
        Tuple of (success, error_message)
        error_message is None on success, or a string explaining the conflict
    """
    from courses.models import TestRegistration

    # Check for duplicate on this test_date
    existing = TestRegistration.objects.filter(
        user=registration.user,
        test=new_test,
        test_date=registration.test_date,
    ).exclude(id=registration.id).first()

    if existing:
        return (
            False,
            f"{registration.user.username} is already registered for {new_test.title}.",
        )

    # Change the test
    registration.test = new_test
    registration.save()
    return True, None
