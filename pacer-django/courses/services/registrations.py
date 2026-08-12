"""
Instructor correction service for test registrations.

Defines the "next not-yet-passed test" used by the record-results page's
walk-in and test-change controls: for a participant, the lowest-numbered
test of the course for which they have no recorded passing result. A
passing result is one where the participant attended and was graded as
having passed; failed, missed, or merely registered-for or ungraded tests
do not count as passed.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from courses.models import Test, TestResult

if TYPE_CHECKING:
    from accounts.models import User
    from courses.models import Course


def get_next_unpassed_test_ids(
    course: Course, user_ids: list[int]
) -> dict[int, int | None]:
    """
    Map each user to the id of their next not-yet-passed test.

    The next not-yet-passed test is the lowest-numbered test of the course
    for which the user has no recorded passing result. Users with a passing
    result for every test map to None.

    Args:
        course: The course whose tests are considered
        user_ids: The users to compute the value for

    Returns:
        Mapping of user id to test id (or None when none remains)
    """
    passed_by_user: dict[int, set[int]] = defaultdict(set)
    rows = TestResult.objects.filter(
        attended=True,
        passed=True,
        test_registration__test__course=course,
        test_registration__user_id__in=user_ids,
    ).values_list("test_registration__user_id", "test_registration__test_id")
    for user_id, test_id in rows:
        passed_by_user[user_id].add(test_id)

    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    result: dict[int, int | None] = {}
    for user_id in user_ids:
        passed = passed_by_user.get(user_id, set())
        next_id: int | None = None
        for test in tests:
            if test.id not in passed:
                next_id = test.id
                break
        result[user_id] = next_id
    return result


def get_next_unpassed_test(course: Course, user: User) -> Test | None:
    """
    Return the participant's next not-yet-passed test, or None.

    Args:
        course: The course whose tests are considered
        user: The participant

    Returns:
        The next not-yet-passed Test, or None when every test is passed
    """
    next_id = get_next_unpassed_test_ids(course, [user.id])[user.id]
    if next_id is None:
        return None
    return Test.objects.get(id=next_id)
