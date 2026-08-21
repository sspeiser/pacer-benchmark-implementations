"""
Per-participant test metrics for a course run's overview page.

All figures are derived at display time from existing test registrations
and results (a participant's whole history in the course); nothing is stored.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from django.utils import timezone

if TYPE_CHECKING:
    from courses.models import Course, TestRegistration


@dataclass
class RunParticipantTestMetrics:
    """Per-participant test figures for the run overview table."""

    user_id: int
    # Total failed sittings across all of the course's tests and all runs.
    total_failed_sittings: int
    # Lowest-numbered test with no passing result (None if all passed).
    next_test_id: int | None = None
    # Failed sittings of the next test; None when there is no next test.
    open_failures: int | None = None
    # Whole days since the most recent test the participant attended;
    # None when they have never attended a test.
    days_since_last_attended: int | None = None
    # Whether any of the participant's registrations is for a future date.
    has_upcoming_registration: bool = False


@dataclass
class RunNextTestSummaryRow:
    """One row of the run's next-test summary table."""

    test_id: int
    running_number: int
    title: str
    up_next: int
    second_plus_try: int


def _load_participant_registrations(
    course: Course, user_ids: Iterable[int]
) -> dict[int, list[TestRegistration]]:
    """Load all non-demo test registrations of the given participants."""
    from courses.models import CourseRun, TestRegistration

    user_ids = list(user_ids)
    if not user_ids:
        return {}

    registrations = (
        TestRegistration.objects.filter(
            test__course=course,
            user_id__in=user_ids,
        )
        .exclude(test_date__course_run__status=CourseRun.Status.DEMO)
        .select_related("result", "test", "test_date")
    )
    by_user: dict[int, list[TestRegistration]] = {}
    for reg in registrations:
        by_user.setdefault(reg.user_id, []).append(reg)
    return by_user


def get_run_participant_test_metrics(
    course: Course, user_ids: Iterable[int]
) -> dict[int, RunParticipantTestMetrics]:
    """
    Compute per-participant test metrics over each participant's whole
    history in the course.

    Returns:
        Mapping of user_id to RunParticipantTestMetrics
    """
    from courses.models import Test

    by_user = _load_participant_registrations(course, user_ids)
    if not by_user:
        return {}

    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    now = timezone.now()

    metrics: dict[int, RunParticipantTestMetrics] = {}
    for user_id, regs in by_user.items():
        total_failed = 0
        failed_by_test: dict[int, int] = {}
        passed_test_ids: set[int] = set()
        last_attended_at: datetime | None = None
        has_upcoming = False

        for reg in regs:
            result = reg.result if hasattr(reg, "result") else None
            if result is not None and result.attended:
                if result.passed is True:
                    passed_test_ids.add(reg.test_id)
                elif result.passed is False:
                    total_failed += 1
                    failed_by_test[reg.test_id] = failed_by_test.get(reg.test_id, 0) + 1
                reg_when = reg.test_date.scheduled_at if reg.test_date else None
                if reg_when is not None and (
                    last_attended_at is None or reg_when > last_attended_at
                ):
                    last_attended_at = reg_when
            if reg.test_date is not None and reg.test_date.scheduled_at > now:
                has_upcoming = True

        next_test_id: int | None = None
        open_failures: int | None = None
        for test in tests:
            if test.id not in passed_test_ids:
                next_test_id = test.id
                open_failures = failed_by_test.get(test.id, 0)
                break

        days_since_last_attended: int | None = None
        if last_attended_at is not None:
            days_since_last_attended = (now - last_attended_at).days

        metrics[user_id] = RunParticipantTestMetrics(
            user_id=user_id,
            total_failed_sittings=total_failed,
            next_test_id=next_test_id,
            open_failures=open_failures,
            days_since_last_attended=days_since_last_attended,
            has_upcoming_registration=has_upcoming,
        )

    return metrics


def get_run_next_test_summary(
    course: Course, user_ids: Iterable[int]
) -> list[RunNextTestSummaryRow]:
    """
    Summarise, for each test of the course in order, how many of the given
    participants have that test as their next test, and how many of those
    have already failed it at least once.
    """
    from courses.models import Test

    tests = list(Test.objects.filter(course=course).order_by("running_number"))

    if not tests:
        return []

    metrics = get_run_participant_test_metrics(course, user_ids)

    rows: list[RunNextTestSummaryRow] = []
    for test in tests:
        up_next = [
            m
            for m in metrics.values()
            if m.next_test_id is not None and m.next_test_id == test.id
        ]
        rows.append(
            RunNextTestSummaryRow(
                test_id=test.id,
                running_number=test.running_number,
                title=test.title,
                up_next=len(up_next),
                second_plus_try=len([m for m in up_next if (m.open_failures or 0) > 0]),
            )
        )
    return rows
