"""
Helpers for working with test registrations and results.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..models import Test, TestRegistration

if TYPE_CHECKING:
    from accounts.models import User
    from courses.models import Course


def next_unpassed_test(user: User, course: Course) -> Test | None:
    """
    Return the lowest-numbered test in the course for which the user
    has no recorded passing result.

    A passing result is one where the user attended and was graded as
    having passed. Tests that were failed, missed, or merely
    registered-for do not count as passed. Returns None if the user
    has a passing result for every test in the course.
    """
    passed_test_ids = (
        TestRegistration.objects.filter(
            user=user,
            test__course=course,
            result__attended=True,
            result__passed=True,
        )
        .values_list("test_id", flat=True)
        .distinct()
    )
    return (
        Test.objects.filter(course=course)
        .exclude(id__in=passed_test_ids)
        .order_by("running_number")
        .first()
    )
