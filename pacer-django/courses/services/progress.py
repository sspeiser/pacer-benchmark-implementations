"""
Progress calculation service for determining unit status.

This module calculates the status of each unit for participants based on:
- Their pace level (marathon/normal/sprint)
- The course run schedule (test dates)
- Their actual progress (started/finished timestamps)
- Test results (passed/failed)

Usage:
    from courses.services import ProgressCalculator

    # For a single participant
    calc = ProgressCalculator(course)
    statuses = calc.get_statuses_for_user(user)

    # For instructor dashboard
    overview = calc.get_participant_overview()
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import Enum
from typing import TYPE_CHECKING, Any

from django.db.models import Prefetch
from django.utils import timezone

if TYPE_CHECKING:
    from accounts.models import User
    from courses.models import (
        Course,
        CourseRun,
        Test,
        TestDate,
        TestRegistration,
        Unit,
        UnitProgress,
    )


class UnitStatus(Enum):
    """Status of a unit for a participant."""

    NOT_YET_DUE = "not_yet_due"  # Grey - not time to start yet
    NOT_STARTED = "not_started"  # Red - should have started but hasn't
    IN_PROGRESS = "in_progress"  # Blue - started and on schedule
    BEHIND = "behind"  # Yellow - started but past due date
    COMPLETED = "completed"  # Green - finished
    COMPLETED_LATE = "completed_late"  # Green variant - finished after due date

    @property
    def css_class(self) -> str:
        """CSS class for styling this status."""
        return {
            UnitStatus.NOT_YET_DUE: "status-grey",
            UnitStatus.NOT_STARTED: "status-red",
            UnitStatus.IN_PROGRESS: "status-blue",
            UnitStatus.BEHIND: "status-yellow",
            UnitStatus.COMPLETED: "status-green",
            UnitStatus.COMPLETED_LATE: "status-green",
        }[self]

    @property
    def label(self) -> str:
        """Human-readable label for this status."""
        return {
            UnitStatus.NOT_YET_DUE: "Not yet due",
            UnitStatus.NOT_STARTED: "Overdue",
            UnitStatus.IN_PROGRESS: "In progress",
            UnitStatus.BEHIND: "Behind schedule",
            UnitStatus.COMPLETED: "Completed",
            UnitStatus.COMPLETED_LATE: "Completed (late)",
        }[self]


class TestStatus(Enum):
    """Status of a test for a participant."""

    NOT_YET_DUE = "not_yet_due"  # Grey - test not yet due
    OVERDUE = "overdue"  # Red - test is due but not taken
    REGISTERED_NOT_GRADED = "registered_not_graded"  # Registered, waiting for grade
    PASSED_ON_TIME = "passed_on_time"  # Passed on time (green)
    PASSED_LATE = "passed_late"  # Passed but late (green)
    FAILED = "failed"  # Failed (red)

    @property
    def css_class(self) -> str:
        """CSS class for styling this test status."""
        return {
            TestStatus.NOT_YET_DUE: "status-grey",
            TestStatus.OVERDUE: "status-red",
            TestStatus.REGISTERED_NOT_GRADED: "status-pending",
            TestStatus.PASSED_ON_TIME: "status-green",
            TestStatus.PASSED_LATE: "status-green",
            TestStatus.FAILED: "status-red",
        }[self]

    @property
    def label(self) -> str:
        """Human-readable label for this test status."""
        return {
            TestStatus.NOT_YET_DUE: "Not yet due",
            TestStatus.OVERDUE: "Overdue",
            TestStatus.REGISTERED_NOT_GRADED: "Pending grade",
            TestStatus.PASSED_ON_TIME: "Passed",
            TestStatus.PASSED_LATE: "Passed (late)",
            TestStatus.FAILED: "Failed",
        }[self]


@dataclass
class UnitStatusResult:
    """Result of status calculation for a single unit."""

    unit_id: int
    unit_number: int
    unit_title: str
    status: UnitStatus
    due_date: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @property
    def is_actionable(self) -> bool:
        """Whether the participant should take action on this unit."""
        return self.status in (UnitStatus.NOT_STARTED, UnitStatus.BEHIND)


@dataclass
class TestStatusResult:
    """Result of status calculation for a single test."""

    test_id: int
    test_number: int
    test_title: str
    status: TestStatus
    due_date: datetime | None = None
    test_date: datetime | None = None  # When test was actually taken
    graded_at: datetime | None = None


class ParticipantStatus(Enum):
    """Overall status of a participant."""

    GREEN = "green"  # On track
    YELLOW = "yellow"  # 2+ units or 1+ test overdue
    RED = "red"  # 4+ units or 2+ tests overdue

    @property
    def css_class(self) -> str:
        return {
            ParticipantStatus.GREEN: "status-green",
            ParticipantStatus.YELLOW: "status-yellow",
            ParticipantStatus.RED: "status-red",
        }[self]

    @property
    def label(self) -> str:
        return {
            ParticipantStatus.GREEN: "On track",
            ParticipantStatus.YELLOW: "Behind",
            ParticipantStatus.RED: "At risk",
        }[self]


@dataclass
class ParticipantOverviewRow:
    """A row in the instructor overview table."""

    user_id: int
    username: str
    first_name: str
    last_name: str
    email: str
    pace: str
    course_runs_count: int
    earliest_course_run: str | None
    units_completed: int
    units_due: int
    tests_completed: int
    tests_due: int
    tests_failed: int
    next_unit_number: int | None
    next_unit_title: str | None
    next_test_number: int | None
    next_test_title: str | None
    overdue_units: int
    overdue_tests: int
    status: ParticipantStatus
    # Whole-history metrics used on the per-run overview page. ``tests_failed``
    # keeps the course-wide "distinct tests whose latest attempt is a fail"
    # meaning; these are the richer per-student figures.
    total_test_failures: int
    open_failures: int | None = None
    days_since_last_attended: int | None = None
    registered_ahead: bool = False

    @property
    def units_percentage(self) -> int:
        if self.units_due == 0:
            return 0
        return round(self.units_completed / self.units_due * 100)

    @property
    def tests_percentage(self) -> int:
        if self.tests_due == 0:
            return 0
        return round(self.tests_completed / self.tests_due * 100)

    @property
    def display_name(self) -> str:
        if self.first_name or self.last_name:
            return f"{self.last_name}, {self.first_name}".strip(", ")
        return self.username


@dataclass
class NextTestSummaryRow:
    """A row in the run overview's next-test distribution summary."""

    test_id: int
    test_number: int
    test_title: str
    up_next: int
    second_or_later_try: int


class ProgressCalculator:
    """
    Calculates unit status for participants in a course run.

    The calculator determines due dates based on test dates and pace level,
    then computes status by comparing due dates against actual progress.

    Attributes:
        course: The Course to calculate progress for
    """

    def __init__(self, course: Course) -> None:
        """
        Initialize calculator for a specific course.

        Args:
            course: The Course to calculate progress for
        """
        self.course = course
        self._units: list[Unit] | None = None
        self._test_dates: list[TestDate] | None = None
        self._tests_by_after_unit: dict[int, Test] | None = None

    def get_statuses_for_user(
        self, user: User, pace: str | None = None
    ) -> list[UnitStatusResult]:
        """
        Get status for all units for a single user.

        Args:
            user: The user to get statuses for
            pace: Pace level override (if None, looks up from CourseUser)

        Returns:
            List of UnitStatusResult ordered by unit number
        """
        from courses.models import TestRegistration, Unit, UnitProgress

        # Get pace if not provided
        if pace is None:
            pace = self._get_user_pace(user)

        # Build schedule for this pace
        schedule = self._build_schedule(pace, user=user)

        # Load units with user's progress and test results in single query
        units = Unit.objects.filter(course=self.course).prefetch_related(
            Prefetch(
                "progress_records",
                queryset=UnitProgress.objects.filter(user=user),
                to_attr="user_progress",
            ),
            Prefetch(
                "tests_after__registrations",
                queryset=TestRegistration.objects.filter(
                    user=user, test_date__course_run__course=self.course
                ).select_related("result"),
                to_attr="user_registrations",
            ),
            "tests_after",
        ).order_by("running_number")

        now = timezone.now()
        results: list[UnitStatusResult] = []

        for unit in units:
            # Access prefetched data
            progress_list: list[UnitProgress] = getattr(unit, "user_progress", [])
            progress = progress_list[0] if progress_list else None
            due_date = schedule.get(unit.id)

            status = self._calculate_status(
                progress=progress, due_date=due_date, now=now
            )

            results.append(
                UnitStatusResult(
                    unit_id=unit.id,
                    unit_number=unit.running_number,
                    unit_title=unit.title,
                    status=status,
                    due_date=due_date,
                    started_at=progress.started_at if progress else None,
                    finished_at=progress.finished_at if progress else None,
                )
            )

        return results

    def get_participant_overview(self) -> dict[int, list[UnitStatusResult]]:
        """
        Get status matrix for all participants in the course run.

        Optimized for instructor dashboard - loads all data in batch.

        Returns:
            Dict mapping user_id to list of UnitStatusResult
        """
        from courses.models import (
            CourseRunEnrollment,
            CourseUser,
            TestRegistration,
            Unit,
            UnitProgress,
        )

        # Get all enrollments for this course, ordered by user and sequence
        all_enrollments = (
            CourseRunEnrollment.objects.filter(course_run__course=self.course)
            .select_related("user", "course_run")
            .order_by("user_id", "sequence")
        )

        if not all_enrollments:
            return {}

        # Group runs by user
        user_runs_map: dict[int, list[CourseRun]] = {}
        participant_ids_set = set()

        for enrollment in all_enrollments:
            user_id = enrollment.user_id
            participant_ids_set.add(user_id)
            if user_id not in user_runs_map:
                user_runs_map[user_id] = []
            user_runs_map[user_id].append(enrollment.course_run)

        participant_ids = list(participant_ids_set)

        # Get pace levels for all participants
        course_users = CourseUser.objects.filter(
            course=self.course, user_id__in=participant_ids, is_participant=True
        )
        pace_by_user: dict[int, str] = {cu.user_id: cu.pace for cu in course_users}

        # Load all units
        units = list(Unit.objects.filter(course=self.course).order_by("running_number"))

        # Batch load all progress records
        all_progress = UnitProgress.objects.filter(
            unit__course=self.course, user_id__in=participant_ids
        )
        # Build lookup: {(user_id, unit_id): UnitProgress}
        progress_lookup: dict[tuple[int, int], UnitProgress] = {
            (p.user_id, p.unit_id): p for p in all_progress
        }

        # Batch load all test registrations with results
        all_registrations = TestRegistration.objects.filter(
            test__course=self.course,
            user_id__in=participant_ids,
            test_date__course_run__course=self.course,
        ).select_related("result", "test")
        # Build lookup: {(user_id, after_unit_id): bool or None}
        test_results_lookup: dict[tuple[int, int], bool | None] = {}
        for reg in all_registrations:
            key = (reg.user_id, reg.test.after_unit_id)
            if hasattr(reg, "result") and reg.result:
                test_results_lookup[key] = reg.result.passed

        # Build schedules cache: key is (pace, tuple(run_ids))
        schedule_cache: dict[tuple[str, tuple[int, ...]], dict[int, datetime]] = {}
        now = timezone.now()

        # Calculate status for each participant
        results: dict[int, list[UnitStatusResult]] = {}
        
        for user_id in participant_ids:
            pace = pace_by_user.get(user_id, "normal")
            runs = user_runs_map.get(user_id, [])

            # Get or build schedule based on pace and specific runs
            run_ids = tuple(r.id for r in runs)
            cache_key = (pace, run_ids)

            if cache_key not in schedule_cache:
                schedule_cache[cache_key] = self._build_schedule(pace, runs=runs)
            schedule = schedule_cache[cache_key]

            user_results: list[UnitStatusResult] = []
            for unit in units:
                progress = progress_lookup.get((user_id, unit.id))
                due_date = schedule.get(unit.id)

                status = self._calculate_status(
                    progress=progress,
                    due_date=due_date,
                    now=now,
                )

                user_results.append(
                    UnitStatusResult(
                        unit_id=unit.id,
                        unit_number=unit.running_number,
                        unit_title=unit.title,
                        status=status,
                        due_date=due_date,
                        started_at=progress.started_at if progress else None,
                        finished_at=progress.finished_at if progress else None,
                    )
                )

            results[user_id] = user_results

        return results

    def get_students_not_enrolled_in_new_runs(self) -> list[dict[str, Any]]:
        """
        Get participants who haven't finished but also haven't registered
        for new course runs, despite one being available.

        Returns:
            List of dicts with student info:
            {
                'user_id': int,
                'username': str,
                'email': str,
                'pace': str,
                'units_completed': int,
                'units_total': int,
                'completion_percentage': float,
                'available_course_run': CourseRun or None,
            }
        """
        from courses.models import CourseRun, CourseRunEnrollment, CourseUser, Unit

        # Get all participants in this course
        participants = CourseUser.objects.filter(
            course=self.course, is_participant=True
        ).select_related("user")

        # Get all units
        total_units = Unit.objects.filter(course=self.course).count()

        # Get all course runs that are still open for enrollment
        available_runs = CourseRun.objects.filter(
            course=self.course, enrollment_open=True
        ).order_by("-start_date")

        if not available_runs.exists():
            # No new runs available, so no students to report
            return []

        latest_available_run = available_runs.first()

        # Get all enrollments
        enrollments = CourseRunEnrollment.objects.filter(
            course_run__course=self.course
        ).select_related("course_run", "user")

        # Build a map of user_id to their enrollments
        user_enrollments: dict[int, list[CourseRunEnrollment]] = {}
        for enrollment in enrollments:
            user_id = enrollment.user_id
            if user_id not in user_enrollments:
                user_enrollments[user_id] = []
            user_enrollments[user_id].append(enrollment)

        # Get progress overview
        overview = self.get_participant_overview()

        result: list[dict[str, Any]] = []

        for participant in participants:
            user_id = participant.user_id

            # Check if they have enrolled in the latest available run
            user_runs = user_enrollments.get(user_id, [])
            enrolled_in_latest = any(
                e.course_run_id == latest_available_run.id if latest_available_run else False
                for e in user_runs
            )

            if enrolled_in_latest:
                # Already enrolled in the latest run, skip
                continue

            # Check completion status
            statuses = overview.get(user_id, [])
            units_completed = sum(
                1
                for s in statuses
                if s.status in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE)
            )

            # If they haven't completed all units
            if units_completed < total_units:
                completion_percentage = (
                    (units_completed / total_units * 100) if total_units > 0 else 0
                )

                result.append(
                    {
                        "user_id": user_id,
                        "username": participant.user.username,
                        "email": participant.user.email,
                        "pace": participant.pace,
                        "units_completed": units_completed,
                        "units_total": total_units,
                        "completion_percentage": round(completion_percentage, 1),
                        "available_course_run": latest_available_run,
                    }
                )

        return result

    def get_summary_stats(self) -> dict[str, int]:
        """
        Get aggregate statistics for the course run.

        Returns:
            Dict with counts like:
            {
                'total_participants': 50,
                'on_track': 35,
                'behind': 10,
                'at_risk': 5,  # Multiple units behind
            }
        """
        overview = self.get_participant_overview()

        total = len(overview)
        behind_count = 0
        at_risk_count = 0

        for _user_id, statuses in overview.items():
            behind_units = sum(
                1
                for s in statuses
                if s.status in (UnitStatus.NOT_STARTED, UnitStatus.BEHIND)
            )
            if behind_units >= 3:
                at_risk_count += 1
            elif behind_units > 0:
                behind_count += 1

        return {
            "total_participants": total,
            "on_track": total - behind_count - at_risk_count,
            "behind": behind_count,
            "at_risk": at_risk_count,
        }

    def get_instructor_overview(
        self, user_ids: list[int] | None = None
    ) -> list[ParticipantOverviewRow]:
        """
        Get comprehensive overview data for participants.

        Returns data for the instructor overview table including:
        - Unit and test completion counts and percentages
        - Failed test count
        - Earliest course run enrolled
        - Next unit and test
        - Overall status (green/yellow/red)

        When ``user_ids`` is provided, only those users are included (e.g. the
        roster of a single course run); otherwise every course participant is.

        Args:
            user_ids: Optional list of user ids to restrict the overview to.

        Returns:
            List of ParticipantOverviewRow sorted by participant name
        """
        from accounts.models import User
        from courses.models import (
            CourseRun,
            CourseRunEnrollment,
            CourseUser,
            Test,
            TestRegistration,
            Unit,
            UnitProgress,
        )

        if user_ids is None:
            # Get all participants. Staff-role users never appear on an overview,
            # so they are excluded up front.
            participants = (
                CourseUser.objects.filter(
                    course=self.course, is_participant=True
                )
                .exclude(user__is_staff=True)
                .select_related("user")
                .order_by("user__last_name", "user__first_name", "user__username")
            )

            if not participants:
                return []

            users = [p.user for p in participants]
            pace_by_user: dict[int, str] = {
                p.user_id: p.pace or "normal" for p in participants
            }
        else:
            if not user_ids:
                return []

            users = list(User.objects.filter(id__in=user_ids, is_staff=False))
            users.sort(key=lambda u: (u.last_name, u.first_name, u.username))

            if not users:
                return []

            course_users = CourseUser.objects.filter(
                course=self.course, user_id__in=[u.id for u in users]
            )
            pace_by_user = {cu.user_id: cu.pace or "normal" for cu in course_users}
            for user in users:
                pace_by_user.setdefault(user.id, "normal")

        participant_ids = [user.id for user in users]

        # Each participant's next not-yet-passed test across their whole history
        # in the course (None when they have passed every test).
        next_test_by_user = next_not_yet_passed_tests_for_users(self.course, users)

        # Get all enrollments for all participants. Enrollments made in a Demo
        # run never contribute to a real run's figures, so they are excluded.
        enrollments = (
            CourseRunEnrollment.objects.filter(
                course_run__course=self.course, user_id__in=participant_ids
            )
            .exclude(course_run__status=CourseRun.RunStatus.DEMO)
            .select_related("course_run")
            .order_by("user_id", "sequence")
        )

        # Group runs by user
        user_runs_map: dict[int, list[CourseRun]] = {}
        for enrollment in enrollments:
            if enrollment.user_id not in user_runs_map:
                user_runs_map[enrollment.user_id] = []
            user_runs_map[enrollment.user_id].append(enrollment.course_run)

        # Load all units and tests
        units = list(Unit.objects.filter(course=self.course).order_by("running_number"))
        tests = list(Test.objects.filter(course=self.course).order_by("running_number"))

        # Batch load all unit progress records
        all_progress = UnitProgress.objects.filter(
            unit__course=self.course, user_id__in=participant_ids
        )
        progress_lookup: dict[tuple[int, int], UnitProgress] = {
            (p.user_id, p.unit_id): p for p in all_progress
        }

        # Batch load all test registrations with results. Results recorded in a
        # Demo run's test dates are excluded from real-run figures.
        all_registrations = TestRegistration.objects.filter(
            test__course=self.course,
            user_id__in=participant_ids,
        ).exclude(
            test_date__course_run__status=CourseRun.RunStatus.DEMO
        ).select_related("result", "test", "test_date")

        # Build lookups for test data
        # {user_id: {test_id: [registrations, ...]}}
        registrations_by_test: dict[int, dict[int, list[TestRegistration]]] = {}
        for reg in all_registrations:
            if reg.user_id not in registrations_by_test:
                registrations_by_test[reg.user_id] = {}
            registrations_by_test[reg.user_id].setdefault(reg.test_id, []).append(reg)

        # Build schedules cache
        schedule_cache: dict[tuple[str, tuple[int, ...]], dict[int, datetime]] = {}
        test_schedule_cache: dict[tuple[str, tuple[int, ...]], dict[int, datetime]] = {}
        now = timezone.now()

        results: list[ParticipantOverviewRow] = []

        for user in users:
            pace = pace_by_user[user.id]

            # Get user specific runs
            runs = user_runs_map.get(user.id, [])
            run_ids = tuple(r.id for r in runs)
            cache_key = (pace, run_ids)

            # Get or build schedules for this configuration
            if cache_key not in schedule_cache:
                schedule_cache[cache_key] = self._build_schedule(pace, runs=runs)
                test_schedule_cache[cache_key] = self._build_test_schedule(pace, runs=runs)

            unit_schedule = schedule_cache[cache_key]
            test_schedule = test_schedule_cache[cache_key]

            # Calculate unit stats
            units_completed = 0
            units_due = 0
            overdue_units = 0
            next_unit_number: int | None = None
            next_unit_title: str | None = None

            for unit in units:
                due_date = unit_schedule.get(unit.id)
                progress = progress_lookup.get((user.id, unit.id))
                is_finished = progress and progress.finished_at

                # Count due units (due date has passed or exists)
                if due_date and due_date <= now:
                    units_due += 1
                    if is_finished:
                        units_completed += 1
                    else:
                        overdue_units += 1

                # Track next unfinished unit
                if not is_finished and next_unit_number is None:
                    next_unit_number = unit.running_number
                    next_unit_title = unit.title

            # Calculate test stats
            tests_completed = 0
            tests_due = 0
            tests_failed = 0
            overdue_tests = 0
            next_test_number: int | None = None
            next_test_title: str | None = None

            user_registrations = registrations_by_test.get(user.id, {})
            user_regs_all = [
                reg for regs in user_registrations.values() for reg in regs
            ]

            # A failed sitting is a test the participant attended and was graded
            # as failing. Counted over their whole history in the course.
            total_test_failures = 0
            for reg in user_regs_all:
                if (
                    hasattr(reg, "result")
                    and reg.result
                    and reg.result.attended
                    and reg.result.passed is False
                ):
                    total_test_failures += 1

            # Failed sittings of the participant's next test; no next test (every
            # test passed) is represented as None, meaning "not a number".
            next_test = next_test_by_user.get(user.id)
            if next_test is not None:
                open_failures = 0
                for reg in user_registrations.get(next_test.id, []):
                    if (
                        hasattr(reg, "result")
                        and reg.result
                        and reg.result.attended
                        and reg.result.passed is False
                    ):
                        open_failures += 1
            else:
                open_failures = None

            # Whole days since the most recent attended test; None when the
            # participant has never attended one.
            attended_dates = [
                reg.test_date.scheduled_at
                for reg in user_regs_all
                if hasattr(reg, "result") and reg.result and reg.result.attended
            ]
            if attended_dates:
                days_since_last_attended = (
                    timezone.localdate() - max(attended_dates).date()
                ).days
            else:
                days_since_last_attended = None

            registered_ahead = any(
                reg.test_date.scheduled_at > now for reg in user_regs_all
            )

            for test in tests:
                due_date = test_schedule.get(test.id)
                regs = user_registrations.get(test.id, [])

                test_status = self._aggregate_test_status(regs, due_date, now)
                is_passed = test_status in (
                    TestStatus.PASSED_ON_TIME,
                    TestStatus.PASSED_LATE,
                )
                is_failed = test_status == TestStatus.FAILED
                has_result = bool(is_passed or is_failed)

                if is_failed:
                    tests_failed += 1
                if is_passed:
                    # Completed counts every passed test regardless of which run's
                    # schedule is in play, so moving a participant between runs
                    # never changes the aggregate.
                    tests_completed += 1

                # Count due tests. A test counts as due once its schedule date has
                # passed, or as soon as a result is recorded (which may happen in a
                # run whose dates lie ahead of the viewed run's schedule).
                if due_date and due_date <= now:
                    tests_due += 1
                    if test_status == TestStatus.OVERDUE:
                        # Never registered or recorded absent and past due
                        overdue_tests += 1
                elif has_result:
                    tests_due += 1

                # Track next unpassed test
                if not is_passed and next_test_number is None:
                    next_test_number = test.running_number
                    next_test_title = test.title

            # Determine overall status
            # Red: 4+ units or 2+ tests overdue
            # Yellow: 2+ units or 1+ test overdue
            # Green: otherwise
            if overdue_units >= 4 or overdue_tests >= 2:
                status = ParticipantStatus.RED
            elif overdue_units >= 2 or overdue_tests >= 1:
                status = ParticipantStatus.YELLOW
            else:
                status = ParticipantStatus.GREEN

            # Get earliest course run (first in the list as it's sorted)
            earliest_run_title = runs[0].title if runs else None

            results.append(
                ParticipantOverviewRow(
                    user_id=user.id,
                    username=user.username,
                    first_name=user.first_name,
                    last_name=user.last_name,
                    email=user.email,
                    pace=pace,
                    course_runs_count=len(runs),
                    earliest_course_run=earliest_run_title,
                    units_completed=units_completed,
                    units_due=units_due,
                    tests_completed=tests_completed,
                    tests_due=tests_due,
                    tests_failed=tests_failed,
                    next_unit_number=next_unit_number,
                    next_unit_title=next_unit_title,
                    next_test_number=next_test_number,
                    next_test_title=next_test_title,
                    overdue_units=overdue_units,
                    overdue_tests=overdue_tests,
                    status=status,
                    total_test_failures=total_test_failures,
                    open_failures=open_failures,
                    days_since_last_attended=days_since_last_attended,
                    registered_ahead=registered_ahead,
                )
            )

        return results

    def get_next_test_summary(self, user_ids: list[int]) -> list[NextTestSummaryRow]:
        """
        Summarise which of the given users is heading into each test next.

        For each test of the course, in order, counts how many of the users
        have that test as their next not-yet-passed test and, of those, how
        many have failed that test at least once. A user who has passed every
        test contributes to no test's count. Every test of the course is
        listed, including those no user has up next.

        Args:
            user_ids: The users to summarise over (e.g. one run's roster).

        Returns:
            List of NextTestSummaryRow ordered by test number.
        """
        from accounts.models import User
        from courses.models import CourseRun, Test, TestRegistration

        users = list(User.objects.filter(id__in=user_ids, is_staff=False))
        tests = list(Test.objects.filter(course=self.course).order_by("running_number"))

        if not users:
            return [
                NextTestSummaryRow(
                    test_id=t.id,
                    test_number=t.running_number,
                    test_title=t.title,
                    up_next=0,
                    second_or_later_try=0,
                )
                for t in tests
            ]

        next_test_by_user = next_not_yet_passed_tests_for_users(self.course, users)

        registrations = TestRegistration.objects.filter(
            test__course=self.course,
            user_id__in=[u.id for u in users],
        ).exclude(
            test_date__course_run__status=CourseRun.RunStatus.DEMO
        ).select_related("result", "test")

        # {user_id: {test_id: failed sitting count}}
        failed_sittings: dict[int, dict[int, int]] = defaultdict(
            lambda: defaultdict(int)
        )
        for reg in registrations:
            if (
                hasattr(reg, "result")
                and reg.result
                and reg.result.attended
                and reg.result.passed is False
            ):
                failed_sittings[reg.user_id][reg.test_id] += 1

        rows: list[NextTestSummaryRow] = []
        for test in tests:
            up_next = 0
            second_or_later = 0
            for user in users:
                if next_test_by_user.get(user.id) == test:
                    up_next += 1
                    if failed_sittings[user.id].get(test.id, 0) >= 1:
                        second_or_later += 1
            rows.append(
                NextTestSummaryRow(
                    test_id=test.id,
                    test_number=test.running_number,
                    test_title=test.title,
                    up_next=up_next,
                    second_or_later_try=second_or_later,
                )
            )
        return rows

    def _get_user_pace(self, user: User) -> str:
        """Get the pace level for a user in this course."""
        from courses.models import CourseUser

        try:
            course_user = CourseUser.objects.get(
                user=user, course=self.course, is_participant=True
            )
            return course_user.pace
        except CourseUser.DoesNotExist:
            return "normal"

    def _get_runs_for_user(self, user: User) -> list[CourseRun]:
        """Get course runs the user is enrolled in, ordered by sequence."""
        from courses.models import CourseRunEnrollment

        enrollments = CourseRunEnrollment.objects.filter(
            user=user, course_run__course=self.course
        ).select_related("course_run").order_by("sequence")

        return [e.course_run for e in enrollments]

    def _build_schedule(
        self,
        pace: str,
        user: User | None = None,
        runs: list[CourseRun] | None = None,
    ) -> dict[int, datetime]:
        """
        Build unit and test due dates based on pace level.

        The schedule calculates when each unit/test is due based on:
        - Number of course runs for the pace (from Course model)
        - CourseRun weeks and excluded weeks (from CourseRun models)
        - Total number of units and tests
        - CourseRunEnrollments to determine which runs the user is in

        Logic:
        - Participant enrolls in N course runs based on their pace
        - Units are distributed evenly across all enrolled course runs
        - Each course run has its own week numbering and exclusions

        Args:
            pace: 'marathon', 'normal', or 'sprint'
            user: Optional user to get specific enrolled runs for
            runs: Optional list of specific runs to use (overrides user)

        Returns:
            Dict mapping unit_id to due datetime
        """
        from courses.models import CourseRun, Unit

        # Determine which runs to use
        available_runs: list[CourseRun] = []

        if runs is not None:
            available_runs = runs
        elif user is not None:
            available_runs = self._get_runs_for_user(user)

        # Get how many course runs this pace needs
        num_required_runs = self.course.get_course_runs_for_pace(pace)

        # If no specific runs found/provided, fall back to default logic
        if not available_runs:
            # Get available course runs for this course (earliest ones, chronological)
            available_runs = list(
                CourseRun.objects.filter(course=self.course).order_by("start_date")[
                    :num_required_runs
                ]
            )

        if not available_runs:
            # No course runs - can't calculate schedule
            return {}

        # 1. Truncate if user has more runs than needed for this pace (e.g. Sprint user with 2 enrollments)
        if len(available_runs) > num_required_runs:
            available_runs = available_runs[:num_required_runs]

        # 2. Check if we need to extend with subsequent runs (e.g. Normal user with only 1 enrollment)
        # Note: We don't auto-fetch subsequent runs if specific runs were provided (user enrollments),
        # because we want to base 'available' dates on what they actually have.
        # BUT we need to account for the MISSING time to project the pace correctly.

        # Calculate total weeks across REAL available runs
        total_real_weeks = 0
        run_week_ranges: list[tuple[int, int, CourseRun]] = []  # (start_week, end_week, run)

        for run in available_runs:
            # Calculate actual weeks for this run (excluding excluded weeks)
            excluded_weeks: list[int] = run.excluded_weeks or []
            actual_weeks = run.weeks - len(excluded_weeks)

            start_week = total_real_weeks + 1
            end_week = total_real_weeks + actual_weeks
            run_week_ranges.append((start_week, end_week, run))
            total_real_weeks += actual_weeks

        # 3. Calculate phantom weeks for missing runs (to stretch pace correctly)
        phantom_weeks = 0
        if len(available_runs) < num_required_runs:
            missing_runs_count = num_required_runs - len(available_runs)
            # Estimate weeks per missing run using the first run's effective length
            if available_runs:
                first_run = available_runs[0]
                effective_weeks = first_run.weeks - len(first_run.excluded_weeks or [])
                phantom_weeks = missing_runs_count * effective_weeks
            else:
                phantom_weeks = missing_runs_count * 12  # Fallback

        projected_total_weeks = total_real_weeks + phantom_weeks

        if projected_total_weeks == 0:
            return {}

        # Build a mapping of overall week numbers to actual dates across all runs
        week_to_date: dict[int, date] = {}
        overall_week = 1

        for start_week, end_week, run in run_week_ranges:
            excluded_weeks_set = set(run.excluded_weeks or [])

            # Calculate the Sunday of the first week
            start_date = run.start_date
            days_until_sunday = (6 - start_date.weekday()) % 7
            # If start_date is already Sunday, days_until_sunday will be 0, which is correct
            first_sunday = start_date + timedelta(days=days_until_sunday)

            current_sunday = first_sunday
            week_num = 1
            run_week = 0

            while run_week < (end_week - start_week + 1):
                # Skip excluded weeks
                if week_num not in excluded_weeks_set:
                    week_to_date[overall_week] = current_sunday
                    overall_week += 1
                    run_week += 1

                # Move to next Sunday
                current_sunday += timedelta(days=7)
                week_num += 1

        # Load units
        units = list(Unit.objects.filter(course=self.course).order_by("running_number"))
        if not units:
            return {}

        schedule: dict[int, datetime] = {}
        total_units = len(units)

        # Calculate due date for each unit
        # Marathon uses ceiling (more time per unit), others use floor
        for i, unit in enumerate(units):
            weeks_per_unit = projected_total_weeks / total_units
            if pace == "marathon":
                # Marathon: use ceiling, unit 1 due week 2, unit 2 due week 3, etc.
                due_week = math.ceil((i + 1) * weeks_per_unit)
            else:
                # Sprint/Normal: use floor
                due_week = math.floor(i * weeks_per_unit) + 1

            # Get the date for this week
            # Only assign date if the calculated due_week falls within the REAL available runs.
            # If it falls into phantom weeks, it's not yet due/scheduled.
            if due_week in week_to_date:
                due_date = week_to_date[due_week]
                # Set due time to end of week (Sunday 23:59)
                schedule[unit.id] = datetime.combine(
                    due_date, time(23, 59, 59), tzinfo=timezone.get_current_timezone()
                )

        return schedule

    def _calculate_status(
        self,
        progress: UnitProgress | None,
        due_date: datetime | None,
        now: datetime,
    ) -> UnitStatus:
        """
        Calculate the status for a single unit.

        Args:
            progress: UnitProgress record (or None if not started)
            due_date: When the unit is due (or None if no schedule)
            now: Current timestamp

        Returns:
            UnitStatus enum value
        """
        # Check completion
        if progress and progress.finished_at:
            if due_date and progress.finished_at > due_date:
                return UnitStatus.COMPLETED_LATE
            return UnitStatus.COMPLETED

        # Check if started
        if progress and progress.started_at:
            if due_date and now > due_date:
                return UnitStatus.BEHIND
            return UnitStatus.IN_PROGRESS

        # Not started
        if due_date is None:
            return UnitStatus.NOT_YET_DUE

        if now < due_date:
            return UnitStatus.NOT_YET_DUE

        return UnitStatus.NOT_STARTED

    def get_test_statuses_for_user(
        self, user: User, pace: str | None = None
    ) -> list[TestStatusResult]:
        """
        Get status for all tests for a single user.

        Args:
            user: The user to get test statuses for
            pace: Pace level override (if None, looks up from CourseUser)

        Returns:
            List of TestStatusResult ordered by test number
        """
        from courses.models import Test, TestRegistration

        # Get pace if not provided
        if pace is None:
            pace = self._get_user_pace(user)

        # Build test schedule for this pace
        test_schedule = self._build_test_schedule(pace, user=user)

        # Load tests with user's registrations and results
        tests = Test.objects.filter(course=self.course).prefetch_related(
            Prefetch(
                "registrations",
                queryset=TestRegistration.objects.filter(user=user).select_related(
                    "result", "test_date"
                ),
                to_attr="user_registrations",
            )
        ).order_by("running_number")

        now = timezone.now()
        results: list[TestStatusResult] = []

        for test in tests:
            registrations: list[TestRegistration] = getattr(test, "user_registrations", [])
            registration = registrations[0] if registrations else None
            due_date = test_schedule.get(test.id)

            status = self._aggregate_test_status(registrations, due_date, now)

            results.append(
                TestStatusResult(
                    test_id=test.id,
                    test_number=test.running_number,
                    test_title=test.title,
                    status=status,
                    due_date=due_date,
                    test_date=registration.test_date.scheduled_at if registration else None,
                    graded_at=(
                        registration.result.recorded_at
                        if registration and hasattr(registration, "result")
                        else None
                    ),
                )
            )

        return results

    def _build_test_schedule(
        self,
        pace: str,
        user: User | None = None,
        runs: list[CourseRun] | None = None,
    ) -> dict[int, datetime]:
        """
        Build test due dates based on pace level.

        Tests are due when their after_unit is due. This ensures tests
        are scheduled after the required content has been covered.

        Args:
            pace: 'marathon', 'normal', or 'sprint'
            user: Optional user to get specific enrolled runs for
            runs: Optional list of specific runs to use (overrides user)

        Returns:
            Dict mapping test_id to due datetime
        """
        from courses.models import Test

        # First, get the unit schedule
        unit_schedule = self._build_schedule(pace, user=user, runs=runs)

        if not unit_schedule:
            return {}

        # Load tests with their after_unit relationship
        tests = list(
            Test.objects.filter(course=self.course)
            .select_related("after_unit")
            .order_by("running_number")
        )

        if not tests:
            return {}

        # Build test schedule: each test is due when its after_unit is due
        schedule: dict[int, datetime] = {}
        for test in tests:
            after_unit_id = test.after_unit_id
            if after_unit_id in unit_schedule:
                schedule[test.id] = unit_schedule[after_unit_id]

        return schedule

    def _calculate_test_status(
        self,
        registration: TestRegistration | None,
        due_date: datetime | None,
        now: datetime,
    ) -> TestStatus:
        """
        Calculate the status for a single test.

        A test is reported as failed only when the student attended it and a
        failing result was recorded. A recorded absence is treated as a test
        that was not taken (not yet due / overdue), and a registered or
        attended test without a recorded pass/fail is awaiting a grade.

        Args:
            registration: TestRegistration record (or None if not registered)
            due_date: When the test is due (or None if no schedule)
            now: Current timestamp

        Returns:
            TestStatus enum value
        """
        if not registration:
            # Not registered - check if overdue
            if due_date is None:
                return TestStatus.NOT_YET_DUE
            if now < due_date:
                return TestStatus.NOT_YET_DUE
            return TestStatus.OVERDUE

        result = registration.result if hasattr(registration, "result") else None

        # Registered or attended but no pass-or-fail decision recorded yet.
        # This is awaiting a grade — never failed, never overdue.
        if result is None or result.passed is None:
            return TestStatus.REGISTERED_NOT_GRADED

        # Attendance is authoritative: a pass/fail stored for a test the
        # student did not attend means the test was not taken.
        if not result.attended:
            if due_date is None:
                return TestStatus.NOT_YET_DUE
            if now < due_date:
                return TestStatus.NOT_YET_DUE
            return TestStatus.OVERDUE

        # Attended and graded.
        if result.passed:
            if due_date and registration.test_date.scheduled_at <= due_date:
                return TestStatus.PASSED_ON_TIME
            return TestStatus.PASSED_LATE
        return TestStatus.FAILED

    def _aggregate_test_status(
        self,
        registrations: list[TestRegistration],
        due_date: datetime | None,
        now: datetime,
    ) -> TestStatus:
        """
        Aggregate a test's status across all of its registrations.

        A definite result (pass or fail) in any registration wins over an
        awaiting-grade state, which wins over a recorded absence (not taken).

        Args:
            registrations: Registrations for the test (may be empty)
            due_date: When the test is due (or None if no schedule)
            now: Current timestamp

        Returns:
            TestStatus enum value
        """
        if not registrations:
            return self._calculate_test_status(None, due_date, now)

        precedence = {
            TestStatus.PASSED_ON_TIME: 4,
            TestStatus.PASSED_LATE: 4,
            TestStatus.FAILED: 3,
            TestStatus.REGISTERED_NOT_GRADED: 2,
            TestStatus.NOT_YET_DUE: 1,
            TestStatus.OVERDUE: 1,
        }
        statuses = [self._calculate_test_status(r, due_date, now) for r in registrations]
        return max(statuses, key=lambda s: precedence[s])


def next_not_yet_passed_tests_for_users(
    course: Course, users: list[User]
) -> dict[int, Test | None]:
    """
    Map each user to their next not-yet-passed test in the course.

    A test counts as passed only when the participant attended it and a
    passing result was recorded. A test that was failed, missed, merely
    registered-for or ungraded is not passed, so it can still be the next
    not-yet-passed test. The next not-yet-passed test is the lowest-numbered
    test in the course for which the user has no such passing result.

    Args:
        course: The course whose tests are considered
        users: The users to compute the mapping for

    Returns:
        Dict mapping user_id to their next not-yet-passed Test, or None when
        the user has a passing result for every test.
    """
    from courses.models import Test, TestRegistration

    tests = list(Test.objects.filter(course=course).order_by("running_number"))
    user_ids = [u.id for u in users]

    passed_by_user: dict[int, set[int]] = defaultdict(set)
    passing_rows = TestRegistration.objects.filter(
        user_id__in=user_ids,
        test__course=course,
        result__attended=True,
        result__passed=True,
    ).values_list("user_id", "test_id")
    for user_id, test_id in passing_rows:
        passed_by_user[user_id].add(test_id)

    result: dict[int, Test | None] = {}
    for user_id in user_ids:
        passed = passed_by_user.get(user_id, set())
        result[user_id] = next((t for t in tests if t.id not in passed), None)
    return result


def next_not_yet_passed_test(course: Course, user: User) -> Test | None:
    """
    Get a single user's next not-yet-passed test in the course.

    Args:
        course: The course whose tests are considered
        user: The user to compute the test for

    Returns:
        The user's next not-yet-passed Test, or None when every test has been
        passed.
    """
    return next_not_yet_passed_tests_for_users(course, [user]).get(user.id)
