"""
Helpers for working with test registrations.

Used by the instructor's record-results page to reconcile the recorded
registrations with what actually happened: finding a participant's next
not-yet-passed test to offer as the default when registering or moving a
registration.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..models import Test, TestRegistration

if TYPE_CHECKING:
    from accounts.models import User

    from ..models import Course


def _passed_test_ids(user: User, course: Course) -> set[int]:
    """IDs of the course's tests for which the user has a passing result.

    A passing result is one where the user attended and was graded as
    having passed. A failed, missed, ungraded, or merely registered-for
    test does not count as passed.
    """
    return set(
        TestRegistration.objects.filter(
            user=user,
            test__course=course,
            result__attended=True,
            result__passed=True,
        ).values_list("test_id", flat=True)
    )


def get_next_unpassed_test(user: User, course: Course) -> Test | None:
    """
    The lowest-numbered test of the course for which the user has no
    passing result.

    Returns None if the user has a passing result for every test of the
    course (or the course has no tests).
    """
    return (
        Test.objects.filter(course=course)
        .exclude(id__in=_passed_test_ids(user, course))
        .order_by("running_number", "id")
        .first()
    )


def next_unpassed_test_map(
    course: Course, user_ids: list[int]
) -> dict[int, Test | None]:
    """
    Batched version of get_next_unpassed_test for many users.

    Returns a mapping of user id to their next not-yet-passed test (or
    None when the user has passed every test), computed without an
    N+1 query.
    """
    tests = list(Test.objects.filter(course=course).order_by("running_number", "id"))
    mapping: dict[int, Test | None] = dict.fromkeys(user_ids, None)
    if not tests:
        return mapping

    passed_pairs = {
        (user_id, test_id)
        for user_id, test_id in TestRegistration.objects.filter(
            user_id__in=user_ids,
            test_id__in=[test.id for test in tests],
            result__attended=True,
            result__passed=True,
        ).values_list("user_id", "test_id")
    }

    for user_id in user_ids:
        for test in tests:
            if (user_id, test.id) not in passed_pairs:
                mapping[user_id] = test
                break

    return mapping
