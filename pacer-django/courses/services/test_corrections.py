"""
Instructor corrections for test registrations: adding walk-ins and re-pointing
a registration to a different test on the same date.

These corrections only change which test a registration is for; they never
create or modify a score or pass/fail decision.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..models import Test, TestResult

if TYPE_CHECKING:
    from accounts.models import User

    from ..models import Course


def _passed_test_ids(
    course: Course, user_ids: list[int]
) -> dict[int, set[int]]:
    """
    Map user_id -> set of test ids in this course that the user has a
    passing result for (attended and graded as passed).
    """
    rows = (
        TestResult.objects.filter(
            attended=True,
            passed=True,
            test_registration__user_id__in=list(user_ids),
            test_registration__test__course=course,
        )
        .values_list("test_registration__user_id", "test_registration__test_id")
    )
    passed_by_user: dict[int, set[int]] = {}
    for user_id, test_id in rows:
        passed_by_user.setdefault(user_id, set()).add(test_id)
    return passed_by_user


def next_not_yet_passed_test(course: Course, user: User) -> Test | None:
    """
    The lowest-numbered test in the course for which the user has no
    recorded passing result.

    A test counts as passed only when the user attended and was graded
    as having passed. Failed, missed, registered-for and ungraded tests
    do not count, so they can still be the next not-yet-passed test.

    Returns None if the user has a passing result for every test.
    """
    passed_ids = _passed_test_ids(course, [user.id]).get(user.id, set())
    for test in course.tests.order_by("course", "running_number"):
        if test.id not in passed_ids:
            return test
    return None


def next_not_yet_passed_test_map(
    course: Course, user_ids: list[int]
) -> dict[int, Test]:
    """
    Next not-yet-passed test for each user, computed with two queries.

    Users without a next not-yet-passed test are omitted from the result.
    """
    user_ids = list(dict.fromkeys(user_ids))
    if not user_ids:
        return {}
    passed_by_user = _passed_test_ids(course, user_ids)
    tests = list(
        Test.objects.filter(course=course).order_by("course", "running_number")
    )
    result: dict[int, Test] = {}
    for user_id in user_ids:
        passed_ids = passed_by_user.get(user_id, set())
        for test in tests:
            if test.id not in passed_ids:
                result[user_id] = test
                break
    return result
