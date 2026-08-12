"""
Instructor corrections to test registrations on a record-results page.

These helpers let an instructor register a participant who showed up but
was not registered (a walk-in), and re-point an existing registration to a
different test of the same course on the same test date. None of them ever
creates or overwrites a score, a pass/fail decision, attendance or a note,
and none of them is bound by a registration deadline or the test date
having already passed.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from courses.models import Test, TestRegistration

if TYPE_CHECKING:
    from accounts.models import User
    from courses.models import Course, TestDate


def next_not_passed_test_ids(course: Course, user_ids: list[int]) -> dict[int, int]:
    """
    Map each given user to the id of their next not-yet-passed test.

    The next not-yet-passed test is the lowest-numbered test of the course
    for which the user has no recorded passing result. A passing result is
    one where the participant attended and was graded as having passed; a
    failed, missed, merely registered-for or ungraded test does not count
    as passed. Users with a passing result for every test are absent from
    the returned map.
    """
    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    if not tests:
        return {}

    passed_rows = TestRegistration.objects.filter(
        user_id__in=user_ids,
        test__course=course,
        result__attended=True,
        result__passed=True,
    ).values_list("user_id", "test_id")

    passed_by_user: dict[int, set[int]] = defaultdict(set)
    for user_id, test_id in passed_rows:
        passed_by_user[user_id].add(test_id)

    next_ids: dict[int, int] = {}
    for user_id in user_ids:
        for test in tests:
            if test.id not in passed_by_user[user_id]:
                next_ids[user_id] = test.id
                break
    return next_ids


def next_not_passed_test(course: Course, user: User) -> Test | None:
    """
    The user's next not-yet-passed test in the course, or None.

    A test counts as passed only when the user attended it and a pass was
    recorded. If the user has passed every test, there is no next
    not-yet-passed test and None is returned.
    """
    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    if not tests:
        return None

    passed_test_ids = set(
        TestRegistration.objects.filter(
            user=user,
            test__course=course,
            result__attended=True,
            result__passed=True,
        ).values_list("test_id", flat=True)
    )

    for test in tests:
        if test.id not in passed_test_ids:
            return test
    return None


def add_walk_in_registration(
    test_date: TestDate, user: User, test: Test
) -> tuple[TestRegistration | None, str | None]:
    """
    Register a participant for a test on the given test date.

    Returns ``(registration, None)`` on success. If the participant already
    has a registration for that test on that date, nothing is created and
    ``(None, error_message)`` is returned instead.
    """
    if TestRegistration.objects.filter(
        user=user, test=test, test_date=test_date
    ).exists():
        return None, (
            f"{user.username} is already registered for {test.title} on this date."
        )
    registration = TestRegistration.objects.create(
        user=user, test=test, test_date=test_date
    )
    return registration, None


def change_registration_test(
    test_date: TestDate, registration: TestRegistration, test: Test
) -> tuple[TestRegistration | None, str | None]:
    """
    Re-point a registration to a different test, staying on the same date.

    Returns ``(registration, None)`` on success. If the participant already
    has a registration for that test on that date (a different one), the
    registration is left unchanged and ``(None, error_message)`` is
    returned. Any recorded score, pass/fail decision, attendance or note on
    the registration is left intact.
    """
    duplicate = (
        TestRegistration.objects.filter(
            user=registration.user, test=test, test_date=test_date
        )
        .exclude(pk=registration.pk)
        .exists()
    )
    if duplicate:
        return None, (
            f"{registration.user.username} is already registered for "
            f"{test.title} on this date."
        )
    registration.test = test
    registration.save(update_fields=["test"])
    return registration, None
