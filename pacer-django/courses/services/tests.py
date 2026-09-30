"""
Test-related services.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from courses.models import Test, TestResult

if TYPE_CHECKING:
    from accounts.models import User
    from courses.models import Course


def next_unpassed_test(course: Course, user: User) -> Test | None:
    """
    Return the course's lowest-numbered test the participant has not yet passed.

    A passing result is one the participant attended and that was graded as
    passed. Failed, missed, ungraded, or merely registered tests do not count
    as passed, so they can still be the next not-yet-passed test. Returns None
    when the participant has a passing result for every test.
    """
    passed_test_ids = set(
        TestResult.objects.filter(
            test_registration__user=user,
            attended=True,
            passed=True,
        ).values_list("test_registration__test_id", flat=True)
    )
    return (
        Test.objects.filter(course=course)
        .order_by("running_number", "id")
        .exclude(id__in=passed_test_ids)
        .first()
    )
