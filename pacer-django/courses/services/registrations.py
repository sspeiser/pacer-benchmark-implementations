"""Service functions for test registrations."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..models import Test, TestRegistration

if TYPE_CHECKING:
    from accounts.models import User

    from ..models import Course


def get_next_not_yet_passed_tests(
    course: Course, users: list[User]
) -> dict[int, Test | None]:
    """
    For each user, find their next not-yet-passed test in the course.

    The next not-yet-passed test is the lowest-numbered test for which the
    user has no recorded passing result (attended and passed). Returns None
    for a user who has passed every test.
    """
    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    user_ids = [user.id for user in users]

    passed_test_ids: dict[int, set[int]] = {user_id: set() for user_id in user_ids}
    registrations = TestRegistration.objects.filter(
        user_id__in=user_ids, test__course=course
    ).select_related("result")
    for reg in registrations:
        result = getattr(reg, "result", None)
        if result is not None and result.attended and result.passed is True:
            passed_test_ids[reg.user_id].add(reg.test_id)

    next_test_map: dict[int, Test | None] = {}
    for user in users:
        next_test_map[user.id] = next(
            (test for test in tests if test.id not in passed_test_ids[user.id]),
            None,
        )
    return next_test_map
