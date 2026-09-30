"""
Helpers for test registration corrections.

Computes each user's next not-yet-passed test, the default target used when
an instructor adds a walk-in or changes a registration's test without
choosing a specific test.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from courses.models import Test, TestResult

if TYPE_CHECKING:
    from accounts.models import User
    from courses.models import Course


def next_unpassed_tests(users: Iterable[User], course: Course) -> dict[int, Test | None]:
    """
    Map each user's id to their next not-yet-passed test in the course.

    A test counts as passed only if the user has a recorded result where
    they attended and were graded as having passed. The next not-yet-passed
    test is the lowest-numbered test without such a result; users who have
    passed every test map to None.
    """
    user_ids = list({user.id for user in users})
    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    if not user_ids or not tests:
        return dict.fromkeys(user_ids, None)

    passed_tests: dict[int, set[int]] = {}
    rows = (
        TestResult.objects.filter(
            attended=True,
            passed=True,
            test_registration__user_id__in=user_ids,
            test_registration__test__course=course,
        )
        .values("test_registration__user_id", "test_registration__test_id")
    )
    for row in rows:
        passed_tests.setdefault(row["test_registration__user_id"], set()).add(
            row["test_registration__test_id"]
        )

    return {
        user_id: next(
            (
                test
                for test in tests
                if test.id not in passed_tests.get(user_id, set())
            ),
            None,
        )
        for user_id in user_ids
    }
