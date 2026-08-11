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
    earliest_course_run: str | None
    course_run_count: int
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
    # Fields for the per-run overview (Requirement 1-4)
    total_test_failures: int = 0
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
    """A row in the next-test summary table."""

    test_number: int
    test_title: str
    up_next: int = 0
    second_or_later_try: int = 0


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

    def get_instructor_overview(self) -> list[ParticipantOverviewRow]:
        """
        Get comprehensive overview data for all participants.

        Returns data for the instructor overview table including:
        - Unit and test completion counts and percentages
        - Failed test count
        - Earliest course run enrolled
        - Next unit and test
        - Overall status (green/yellow/red)

        Returns:
            List of ParticipantOverviewRow sorted by participant name
        """
        from courses.models import (
            CourseRun,
            CourseRunEnrollment,
            CourseUser,
            Test,
            TestRegistration,
            Unit,
            UnitProgress,
        )

        # Get all participants
        participants = CourseUser.objects.filter(
            course=self.course, is_participant=True
        ).select_related("user").order_by("user__last_name", "user__first_name", "user__username")

        if not participants:
            return []

        participant_ids = [p.user_id for p in participants]

        # Get all enrollments for all participants
        enrollments = CourseRunEnrollment.objects.filter(
            course_run__course=self.course, user_id__in=participant_ids
        ).select_related("course_run").order_by("user_id", "sequence")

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

        # Batch load all test registrations with results
        all_registrations = TestRegistration.objects.filter(
            test__course=self.course,
            user_id__in=participant_ids,
        ).select_related("result", "test", "test_date")

        # Build lookups for test data
        # {user_id: {test_id: registration}}
        registration_lookup: dict[int, dict[int, TestRegistration]] = {}
        for all_reg in all_registrations:
            if all_reg.user_id not in registration_lookup:
                registration_lookup[all_reg.user_id] = {}
            # Keep the most recent registration for each test
            existing = registration_lookup[all_reg.user_id].get(all_reg.test_id)
            if existing is None or (all_reg.test_date and existing.test_date and
                                    all_reg.test_date.scheduled_at > existing.test_date.scheduled_at):
                registration_lookup[all_reg.user_id][all_reg.test_id] = all_reg

        # Build schedules cache
        schedule_cache: dict[tuple[str, tuple[int, ...]], dict[int, datetime]] = {}
        test_schedule_cache: dict[tuple[str, tuple[int, ...]], dict[int, datetime]] = {}
        now = timezone.now()

        results: list[ParticipantOverviewRow] = []

        for participant in participants:
            user = participant.user
            pace = participant.pace or "normal"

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

            user_registrations = registration_lookup.get(user.id, {})

            for test in tests:
                due_date = test_schedule.get(test.id)
                reg: TestRegistration | None = user_registrations.get(test.id)

                is_passed = (
                    reg is not None
                    and hasattr(reg, "result")
                    and reg.result is not None
                    and reg.result.passed is True
                )
                is_failed = (
                    reg is not None
                    and hasattr(reg, "result")
                    and reg.result is not None
                    and reg.result.attended
                    and reg.result.passed is False
                )
                # A test counts as overdue when the student effectively has no
                # outcome: never registered, or recorded as absent. An ungraded
                # registration (attended but no pass/fail) stays pending grade.
                effective_no_outcome = (
                    reg is None
                    or (hasattr(reg, "result") and reg.result is not None
                        and not reg.result.attended)
                )

                if is_failed:
                    tests_failed += 1

                # Count due tests
                if due_date and due_date <= now:
                    tests_due += 1
                    if is_passed:
                        tests_completed += 1
                    elif effective_no_outcome:
                        overdue_tests += 1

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

            # Count non-Demo runs the user is enrolled in
            course_run_count = sum(
                1 for r in runs if r.status != CourseRun.Status.DEMO
            )

            results.append(
                ParticipantOverviewRow(
                    user_id=user.id,
                    username=user.username,
                    first_name=user.first_name,
                    last_name=user.last_name,
                    email=user.email,
                    pace=pace,
                    earliest_course_run=earliest_run_title,
                    course_run_count=course_run_count,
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
                )
            )

        return results

    def get_run_overview(
        self, course_run: Any  # CourseRun
    ) -> tuple[list[ParticipantOverviewRow], list[NextTestSummaryRow]]:
        """
        Get comprehensive overview data for participants enrolled in a specific run.

        Like get_instructor_overview but scoped to one course run's roster.

        - Excludes staff users from the roster entirely.
        - Excludes Demo-run enrollments: a user appears only if enrolled in this
          (non-Demo) run; their test results are aggregated across all
          non-Demo-run registrations.
        - course_run_count reflects the number of non-Demo runs the user is in.

        Args:
            course_run: The CourseRun to scope the overview to

        Returns:
            List of ParticipantOverviewRow sorted by participant name
        """
        from courses.models import (
            CourseRun,
            CourseRunEnrollment,
            CourseUser,
            Test,
            TestRegistration,
            Unit,
            UnitProgress,
        )

        # Get participants enrolled in this specific run only (no Demo filtering
        # needed at roster level since we are already scoped to this run; the
        # caller should not call this with a Demo run for progression figures).
        enrollments = CourseRunEnrollment.objects.filter(
            course_run=course_run
        ).select_related("user").order_by("user__last_name", "user__first_name", "user__username")

        if not enrollments:
            return [], []

        participant_users = [e.user for e in enrollments]
        # Exclude staff users (Requirement 6)
        participant_users = [u for u in participant_users if not u.is_staff]
        if not participant_users:
            return [], []

        participant_ids = [u.id for u in participant_users]

        # Get pace levels for all participants
        course_users = CourseUser.objects.filter(
            course=self.course, user_id__in=participant_ids, is_participant=True
        )
        pace_by_user: dict[int, str] = {cu.user_id: cu.pace for cu in course_users}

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

        # Batch load ALL test registrations with results across every course run.
        # We need both a "best result by test" map AND all registrations for counting
        # total failures, open failures, days since last attended, etc.
        all_registrations = TestRegistration.objects.filter(
            test__course=self.course,
            user_id__in=participant_ids,
        ).select_related("result", "test", "test_date__course_run")

        # Build per-user lookup of best result by test number (running_number),
        # excluding Demo-run registrations.
        # {user_id: {test_running_number: registration with best result}}
        user_test_map: dict[int, dict[int, TestRegistration]] = {}
        # Also build a list of ALL non-Demo registrations per user for aggregate counts
        # {user_id: [TestRegistration]}
        user_all_regs: dict[int, list[TestRegistration]] = {}
        for reg in all_registrations:
            # Skip registrations tied to Demo runs (Requirement 6)
            td = reg.test_date
            if td is None:
                continue
            cr = getattr(td, "course_run", None)
            if cr is not None and cr.status == CourseRun.Status.DEMO:
                continue

            user_id = reg.user_id
            test_num = reg.test.running_number
            if user_id not in user_test_map:
                user_test_map[user_id] = {}
            if user_id not in user_all_regs:
                user_all_regs[user_id] = []

            user_all_regs[user_id].append(reg)

            existing = user_test_map[user_id].get(test_num)
            # Prefer a passed result over anything else; otherwise keep latest.
            if self._reg_is_better(reg, existing):
                user_test_map[user_id][test_num] = reg

        # Build map of user -> all non-Demo enrollments (for course_run_count)
        user_non_demo_enrollments = CourseRunEnrollment.objects.filter(
            user_id__in=participant_ids,
            course_run__course=self.course,
        ).select_related("course_run")
        user_run_counts: dict[int, int] = {}
        for ue in user_non_demo_enrollments:
            if ue.course_run.status != CourseRun.Status.DEMO:
                user_run_counts[ue.user_id] = user_run_counts.get(ue.user_id, 0) + 1

        # Build schedules for this run (schedule is run-specific)
        now = timezone.now()
        results: list[ParticipantOverviewRow] = []

        for enrollment in enrollments:
            user = enrollment.user
            # Skip staff users (already filtered above but double-check)
            if user.is_staff:
                continue

            pace = pace_by_user.get(user.id, "normal")

            # Build schedule using just this run (schedule-derived status varies by run)
            unit_schedule = self._build_schedule(pace, runs=[course_run])
            test_schedule = self._build_test_schedule(pace, runs=[course_run])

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

                if due_date and due_date <= now:
                    units_due += 1
                    if is_finished:
                        units_completed += 1
                    else:
                        overdue_units += 1

                if not is_finished and next_unit_number is None:
                    next_unit_number = unit.running_number
                    next_unit_title = unit.title

            # Calculate test stats using cross-run aggregated results
            tests_completed = 0
            tests_due = 0
            tests_failed = 0
            overdue_tests = 0
            next_test_number: int | None = None
            next_test_title: str | None = None

            user_tests = user_test_map.get(user.id, {})

            for test in tests:
                due_date = test_schedule.get(test.id)
                test_reg: TestRegistration | None = user_tests.get(test.running_number)

                is_passed = (
                    test_reg is not None
                    and hasattr(test_reg, "result")
                    and test_reg.result is not None
                    and test_reg.result.passed is True
                )
                is_failed = (
                    test_reg is not None
                    and hasattr(test_reg, "result")
                    and test_reg.result is not None
                    and test_reg.result.attended
                    and test_reg.result.passed is False
                )
                # A test counts as overdue when the student effectively has no
                # outcome: never registered, or recorded as absent. An ungraded
                # registration stays pending grade.
                effective_no_outcome = (
                    test_reg is None
                    or (hasattr(test_reg, "result") and test_reg.result is not None
                        and not test_reg.result.attended)
                )

                if is_failed:
                    tests_failed += 1

                if due_date and due_date <= now:
                    tests_due += 1
                    if is_passed:
                        tests_completed += 1
                    elif effective_no_outcome:
                        overdue_tests += 1

                if not is_passed and next_test_number is None:
                    next_test_number = test.running_number
                    next_test_title = test.title

            # --- New per-student metrics (Requirements 1-4) ---
            all_regs = user_all_regs.get(user.id, [])

            # 1. Total test failures: count ALL failed sittings across all tests/runs
            total_test_failures = 0
            for r in all_regs:
                res = getattr(r, "result", None)
                if res is not None and res.attended and res.passed is False:
                    total_test_failures += 1

            # 2. Open failures: failed sittings of the next test
            open_failures: int | None = None
            if next_test_number is not None:
                open_failures = 0
                for r in all_regs:
                    if r.test.running_number == next_test_number:
                        res = getattr(r, "result", None)
                        if res is not None and res.attended and res.passed is False:
                            open_failures += 1

            # 3. Days since last attended test
            days_since_last_attended: int | None = None
            last_attended_dt: datetime | None = None
            for r in all_regs:
                res = getattr(r, "result", None)
                if (res is not None and res.attended and res.recorded_at
                        and (last_attended_dt is None or res.recorded_at > last_attended_dt)):
                    last_attended_dt = res.recorded_at
            if last_attended_dt is not None:
                days_since_last_attended = (now.date() - last_attended_dt.date()).days

            # 4. Registered ahead: any registration for a future test date?
            registered_ahead = False
            for r in all_regs:
                td = r.test_date
                if td is not None and td.scheduled_at > now:
                    registered_ahead = True
                    break

            # Determine overall status
            if overdue_units >= 4 or overdue_tests >= 2:
                status = ParticipantStatus.RED
            elif overdue_units >= 2 or overdue_tests >= 1:
                status = ParticipantStatus.YELLOW
            else:
                status = ParticipantStatus.GREEN

            results.append(
                ParticipantOverviewRow(
                    user_id=user.id,
                    username=user.username,
                    first_name=user.first_name,
                    last_name=user.last_name,
                    email=user.email,
                    pace=pace,
                    earliest_course_run=course_run.title,
                    course_run_count=user_run_counts.get(user.id, 0),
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

        # --- Next-test summary (Requirement 6) ---
        # For each test of the course, count:
        #   up_next: how many participants have this test as their next test
        #   second_or_later_try: of those, how many have >=1 failed sitting of it
        summary_rows: list[NextTestSummaryRow] = []
        for test in tests:
            row = NextTestSummaryRow(
                test_number=test.running_number,
                test_title=test.title,
            )
            for p in results:
                if p.next_test_number == test.running_number:
                    row.up_next += 1
                    # Check if this participant has any failed sitting of this test
                    user_regs = user_all_regs.get(p.user_id, [])
                    has_failed = any(
                        getattr(r, "result", None) is not None
                        and r.result.attended
                        and r.result.passed is False
                        for r in user_regs
                        if r.test.running_number == test.running_number
                    )
                    if has_failed:
                        row.second_or_later_try += 1
            summary_rows.append(row)

        return results, summary_rows

    def _reg_is_better(
        self, new_reg: Any, existing: Any | None
    ) -> bool:
        """Return True if new_reg should replace existing as the 'best' result.

        Priority: passed > attended-without-grade > absent/registered-only > later timestamp.
        """
        if existing is None:
            return True
        new_result = getattr(new_reg, "result", None)
        old_result = getattr(existing, "result", None)
        new_passed = new_result and getattr(new_result, "passed", None)
        old_passed = old_result and getattr(old_result, "passed", None)
        # Passed beats non-passed
        if new_passed is True and old_passed is not True:
            return True
        if new_passed is not True and old_passed is True:
            return False
        # Among non-passed results, prefer attended over not-attended
        new_attended = bool(new_result and getattr(new_result, "attended", False))
        old_attended = bool(old_result and getattr(old_result, "attended", False))
        if new_attended and not old_attended:
            return True
        if not new_attended and old_attended:
            return False
        # Otherwise keep the later registration
        new_dt = getattr(new_reg, "registered_at", None)
        old_dt = getattr(existing, "registered_at", None)
        if new_dt and old_dt:
            return bool(new_dt > old_dt)
        return True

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

            status = self._calculate_test_status(
                registration=registration, due_date=due_date, now=now
            )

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

        Rules (attendance-aware):
        - Failed: attended=True AND passed=False — and in no other case.
        - Passed: attended=True AND passed=True (on-time or late distinction preserved).
        - Absent (attended=False with any result): treated as "not taken".
          Before due date -> Not yet due; after due date -> Overdue.
        - Registered or attended, no pass/fail recorded -> Pending grade
          (never overdue, never failed).
        - Never registered: before due date -> Not yet due; after -> Overdue.

        Args:
            registration: TestRegistration record (or None if not registered)
            due_date: When the test is due (or None if no schedule)
            now: Current timestamp

        Returns:
            TestStatus enum value
        """
        # Not registered — unchanged behavior
        if not registration:
            if due_date is None or now < due_date:
                return TestStatus.NOT_YET_DUE
            return TestStatus.OVERDUE

        result = getattr(registration, "result", None)

        if result and result.passed is not None:
            # Has a definitive pass/fail decision recorded
            if not result.attended:
                # Absence is authoritative — treated as "not taken"
                if due_date is None or now < due_date:
                    return TestStatus.NOT_YET_DUE
                return TestStatus.OVERDUE

            # Attended with pass/fail decision
            if result.passed:
                if due_date and registration.test_date.scheduled_at <= due_date:
                    return TestStatus.PASSED_ON_TIME
                return TestStatus.PASSED_LATE
            return TestStatus.FAILED

        # No pass/fail decision recorded (either no result, or result without
        # a pass/fail value). The student is registered or attended but hasn't
        # been graded yet — never overdue, always pending grade.
        return TestStatus.REGISTERED_NOT_GRADED
