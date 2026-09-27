"""
Services for test registrations.

This module provides helpers for instructor corrections on the
record-results page:
- next_not_passed_test: Resolve a participant's next not-yet-passed test
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from accounts.models import User
    from courses.models import Course

from ..models import Test, TestRegistration


def next_not_passed_test(course: Course, user: User) -> Test | None:
    """
    Get the participant's next not-yet-passed test in the course.

    This is the lowest-numbered test for which the user has no recorded
    passing result. A passing result is one where the user attended and
    was graded as having passed. A test that was failed, missed, or is
    merely registered-for or ungraded does not count as passed, so it can
    still be the next not-yet-passed test.

    Args:
        course: The course whose tests to consider
        user: The participant

    Returns:
        The next not-yet-passed Test, or None if the user has a passing
        result for every test of the course
    """
    passed_test_ids = set(
        TestRegistration.objects.filter(
            user=user,
            test__course=course,
            result__attended=True,
            result__passed=True,
        ).values_list("test_id", flat=True)
    )

    for test in Test.objects.filter(course=course).order_by("running_number"):
        if test.id not in passed_test_ids:
            return test
    return None
