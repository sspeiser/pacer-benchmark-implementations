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


import math
from datetime import datetime, time, timedelta
from enum import Enum

from django.db.models import Prefetch
from django.utils import timezone


class UnitStatus(Enum):
    """Status of a unit for a participant."""

    NOT_YET_DUE = "not_yet_due"  # Grey - not time to start yet
    NOT_STARTED = "not_started"  # Red - should have started but hasn't
    IN_PROGRESS = "in_progress"  # Blue - started and on schedule
    BEHIND = "behind"  # Yellow - started but past due date
    COMPLETED = "completed"  # Green - finished
    COMPLETED_LATE = "completed_late"  # Green variant - finished after due date

    @property
    def css_class(self):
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
    def label(self):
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
    def css_class(self):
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
    def label(self):
        """Human-readable label for this test status."""
        return {
            TestStatus.NOT_YET_DUE: "Not yet due",
            TestStatus.OVERDUE: "Overdue",
            TestStatus.REGISTERED_NOT_GRADED: "Pending grade",
            TestStatus.PASSED_ON_TIME: "Passed",
            TestStatus.PASSED_LATE: "Passed (late)",
            TestStatus.FAILED: "Failed",
        }[self]


class UnitStatusResult:
    """Result of status calculation for a single unit."""

    def __init__(self, unit_id, unit_number, unit_title, status, due_date=None, started_at=None, finished_at=None):
        self.unit_id = unit_id
        self.unit_number = unit_number
        self.unit_title = unit_title
        self.status = status
        self.due_date = due_date
        self.started_at = started_at
        self.finished_at = finished_at

    @property
    def is_actionable(self):
        """Whether the participant should take action on this unit."""
        return self.status in (UnitStatus.NOT_STARTED, UnitStatus.BEHIND)


class TestStatusResult:
    """Result of status calculation for a single test."""

    def __init__(self, test_id, test_number, test_title, status, due_date=None, test_date=None, graded_at=None):
        self.test_id = test_id
        self.test_number = test_number
        self.test_title = test_title
        self.status = status
        self.due_date = due_date
        self.test_date = test_date  # When test was actually taken
        self.graded_at = graded_at


class ParticipantStatus(Enum):
    """Overall status of a participant."""

    GREEN = "green"  # On track
    YELLOW = "yellow"  # 2+ units or 1+ test overdue
    RED = "red"  # 4+ units or 2+ tests overdue

    @property
    def css_class(self):
        return {
            ParticipantStatus.GREEN: "status-green",
            ParticipantStatus.YELLOW: "status-yellow",
            ParticipantStatus.RED: "status-red",
        }[self]

    @property
    def label(self):
        return {
            ParticipantStatus.GREEN: "On track",
            ParticipantStatus.YELLOW: "Behind",
            ParticipantStatus.RED: "At risk",
        }[self]


class ParticipantOverviewRow:
    """A row in the instructor overview table."""

    def __init__(
        self,
        user_id,
        username,
        first_name,
        last_name,
        email,
        pace,
        earliest_course_run,
        course_runs_count,
        units_completed,
        units_due,
        tests_completed,
        tests_due,
        test_failures,
        tests_failed=None,
        open_failures=None,
        days_since_last_attended=None,
        has_future_registration=False,
        next_unit_number=None,
        next_unit_title=None,
        next_test_number=None,
        next_test_title=None,
        overdue_units=0,
        overdue_tests=0,
        status=None,
    ):
        self.user_id = user_id
        self.username = username
        self.first_name = first_name
        self.last_name = last_name
        self.email = email
        self.pace = pace
        self.earliest_course_run = earliest_course_run
        self.course_runs_count = course_runs_count
        self.units_completed = units_completed
        self.units_due = units_due
        self.tests_completed = tests_completed
        self.tests_due = tests_due
        # Total failed sittings across all tests and all registrations (new metric)
        self.test_failures = test_failures
        # Count of distinct tests whose latest attempt is a fail (old metric, kept for backward compat)
        self.tests_failed = tests_failed if tests_failed is not None else 0
        # Failed sittings of the next test only
        self.open_failures = open_failures if open_failures is not None else 0
        # Days since last attended test (None if never attended)
        self.days_since_last_attended = days_since_last_attended
        # Whether they have any registration for a future date
        self.has_future_registration = has_future_registration
        self.next_unit_number = next_unit_number
        self.next_unit_title = next_unit_title
        self.next_test_number = next_test_number
        self.next_test_title = next_test_title
        self.overdue_units = overdue_units
        self.overdue_tests = overdue_tests
        self.status = status

    @property
    def units_percentage(self):
        if self.units_due == 0:
            return 0
        return round(self.units_completed / self.units_due * 100)

    @property
    def tests_percentage(self):
        if self.tests_due == 0:
            return 0
        return round(self.tests_completed / self.tests_due * 100)

    @property
    def display_name(self):
        if self.first_name or self.last_name:
            return f"{self.last_name}, {self.first_name}".strip(", ")
        return self.username


class ProgressCalculator:
    """
    Calculates unit status for participants in a course run.

    The calculator determines due dates based on test dates and pace level,
    then computes status by comparing due dates against actual progress.

    Attributes:
    """

    def __init__(self, course):
        """
        Initialize calculator for a specific course.

        Args:
        """
        self.course = course
        self._units = None
        self._test_dates = None
        self._tests_by_after_unit = None

    def get_statuses_for_user(
        self, user, pace = None
    ):
        """
        Get status for all units for a single user.

        Args:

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
        results = []

        for unit in units:
            # Access prefetched data
            progress_list = getattr(unit, "user_progress", [])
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

    def get_participant_overview(self):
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
        user_runs_map = {}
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
        pace_by_user = {cu.user_id: cu.pace for cu in course_users}

        # Load all units
        units = list(Unit.objects.filter(course=self.course).order_by("running_number"))

        # Batch load all progress records
        all_progress = UnitProgress.objects.filter(
            unit__course=self.course, user_id__in=participant_ids
        )
        # Build lookup: {(user_id, unit_id): UnitProgress}
        progress_lookup = {
            (p.user_id, p.unit_id): p for p in all_progress
        }

        # Batch load all test registrations with results
        all_registrations = TestRegistration.objects.filter(
            test__course=self.course,
            user_id__in=participant_ids,
            test_date__course_run__course=self.course,
        ).select_related("result", "test")
        # Build lookup: {(user_id, after_unit_id): bool or None}
        test_results_lookup = {}
        for reg in all_registrations:
            key = (reg.user_id, reg.test.after_unit_id)
            if hasattr(reg, "result") and reg.result:
                test_results_lookup[key] = reg.result.passed

        # Build schedules cache: key is (pace, tuple(run_ids))
        schedule_cache = {}
        now = timezone.now()

        # Calculate status for each participant
        results = {}
        
        for user_id in participant_ids:
            pace = pace_by_user.get(user_id, "normal")
            runs = user_runs_map.get(user_id, [])

            # Get or build schedule based on pace and specific runs
            run_ids = tuple(r.id for r in runs)
            cache_key = (pace, run_ids)

            if cache_key not in schedule_cache:
                schedule_cache[cache_key] = self._build_schedule(pace, runs=runs)
            schedule = schedule_cache[cache_key]

            user_results = []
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

    def get_students_not_enrolled_in_new_runs(self):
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
        user_enrollments = {}
        for enrollment in enrollments:
            user_id = enrollment.user_id
            if user_id not in user_enrollments:
                user_enrollments[user_id] = []
            user_enrollments[user_id].append(enrollment)

        # Get progress overview
        overview = self.get_participant_overview()

        result = []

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

    def get_summary_stats(self):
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

    def get_instructor_overview(self, course_run=None):
        """
        Get comprehensive overview data for all participants.

        If course_run is given, the roster is scoped to exactly the
        participants enrolled in that run; otherwise every participant of
        the course is included.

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

        # Get all participants, excluding staff-role users (they never appear
        # in progression figures)
        participants = CourseUser.objects.filter(
            course=self.course, is_participant=True
        ).exclude(user__is_staff=True).select_related("user").order_by("user__last_name", "user__first_name", "user__username")

        # Scope the roster to a single run's enrolled participants, if given
        if course_run is not None:
            enrolled_user_ids = list(
                CourseRunEnrollment.objects.filter(
                    course_run=course_run
                ).values_list("user_id", flat=True)
            )
            participants = participants.filter(user_id__in=enrolled_user_ids)

        if not participants:
            return []

        participant_ids = [p.user_id for p in participants]

        # Get all enrollments for all participants. Demo-run enrollments never
        # contribute to progression figures, so they are excluded here.
        enrollments = CourseRunEnrollment.objects.filter(
            course_run__course=self.course, user_id__in=participant_ids
        ).exclude(
            course_run__status=CourseRun.Status.DEMO
        ).select_related("course_run").order_by("user_id", "sequence")

        # Group runs by user
        user_runs_map = {}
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
        progress_lookup = {
            (p.user_id, p.unit_id): p for p in all_progress
        }

        # Batch load all test registrations with results. Results recorded in a
        # Demo run must not leak into a real run's figures, so those are excluded.
        all_registrations = TestRegistration.objects.filter(
            test__course=self.course,
            user_id__in=participant_ids,
        ).exclude(
            test_date__course_run__status=CourseRun.Status.DEMO
        ).select_related("result", "test", "test_date")

        # Build lookups for test data
        # {user_id: {test_id: list of all registrations }}  - ALL registrations per test
        all_registrations_lookup = {}
        # {user_id: {test_id: most recent registration}} - latest only (for current status)
        registration_lookup = {}
        for reg in all_registrations:
            uid = reg.user_id
            tid = reg.test_id
            if uid not in all_registrations_lookup:
                all_registrations_lookup[uid] = {}
                registration_lookup[uid] = {}
            if tid not in all_registrations_lookup[uid]:
                all_registrations_lookup[uid][tid] = []
            all_registrations_lookup[uid][tid].append(reg)
            # Keep the most recent registration for each test
            existing = registration_lookup[uid].get(tid)
            if existing is None or (reg.test_date and existing.test_date and
                                    reg.test_date.scheduled_at > existing.test_date.scheduled_at):
                registration_lookup[uid][tid] = reg

        # Build schedules cache
        schedule_cache = {}
        test_schedule_cache = {}
        now = timezone.now()

        results = []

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
            next_unit_number = None
            next_unit_title = None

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
            overdue_tests = 0
            next_test_number = None
            next_test_title = None

            user_registrations = registration_lookup.get(user.id, {})
            all_user_regs = all_registrations_lookup.get(user.id, {})

            # Determine which test is the "next test" (lowest with no passing result)
            for test in tests:
                reg = user_registrations.get(test.id)
                result = reg.result if reg and hasattr(reg, "result") and reg.result else None
                is_passed = bool(result and result.attended and result.passed is True)

                # Test completed count: only count once per test (if they passed at some point)
                if is_passed:
                    tests_completed += 1

                # Count due tests
                due_date = test_schedule.get(test.id)
                if due_date and due_date <= now:
                    tests_due += 1
                    if not reg:
                        # Not registered and overdue
                        overdue_tests += 1

                # Track next unpassed test
                if not is_passed and next_test_number is None:
                    next_test_number = test.running_number
                    next_test_title = test.title

            # Count total failed sittings across ALL registrations for ALL tests
            total_test_failures = 0
            open_failures = 0
            last_attended_date = None
            has_future_registration = False

            for test in tests:
                regs_for_test = all_user_regs.get(test.id, [])
                for reg in regs_for_test:
                    result_obj = getattr(reg, "result", None)
                    if result_obj is not None and result_obj.attended:
                        # Check if this is a failed sitting (attended + passed=False)
                        if result_obj.passed is False:
                            total_test_failures += 1
                            # Check if this test is the next test for open failures
                            if test.running_number == next_test_number:
                                open_failures += 1
                        # Track last attended date (any attended test, pass or fail)
                        scheduled_at = reg.test_date.scheduled_at if reg.test_date else None
                        if scheduled_at is not None:
                            if last_attended_date is None or scheduled_at > last_attended_date:
                                last_attended_date = scheduled_at
                    # Check for future registration (any registration with future date)
                    test_dt = reg.test_date.scheduled_at if reg.test_date else None
                    if test_dt is not None and test_dt > now:
                        has_future_registration = True

            # Calculate days since last attended
            if last_attended_date is not None:
                # Ensure timezone-aware comparison
                if timezone.is_aware(last_attended_date) and timezone.is_naive(now):
                    now_for_calc = timezone.make_aware(now, timezone.get_current_timezone())
                elif timezone.is_naive(last_attended_date) and timezone.is_aware(now):
                    now_for_calc = timezone.make_naive(now)
                else:
                    now_for_calc = now
                delta = now_for_calc - last_attended_date
                days_since_last_attended = delta.days
            else:
                days_since_last_attended = None

            # Compute old-style tests_failed: distinct tests whose LATEST attempt is a fail
            # (kept for backward compatibility with course-wide instructor overview)
            old_style_tests_failed = 0
            for test in tests:
                reg = user_registrations.get(test.id)
                if reg:
                    result_obj = getattr(reg, "result", None)
                    if result_obj is not None and result_obj.attended and result_obj.passed is False:
                        old_style_tests_failed += 1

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
                    earliest_course_run=earliest_run_title,
                    course_runs_count=len(runs),
                    units_completed=units_completed,
                    units_due=units_due,
                    tests_completed=tests_completed,
                    tests_due=tests_due,
                    test_failures=total_test_failures,
                    tests_failed=old_style_tests_failed,
                    open_failures=open_failures,
                    days_since_last_attended=days_since_last_attended,
                    has_future_registration=has_future_registration,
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

    def get_next_test_summary(self, course_run=None):
        """
        Compute a summary of next-test distribution over this run's participants.

        Returns one row per course test with:
        - Test number and title
        - up_next: how many participants have this as their next test
        - second_or_later_try: how many of those have at least one failed sitting

        If course_run is given, the roster is scoped to that run's enrolled participants.

        Returns:
            List of dicts with keys: test_number, test_title, up_next, second_or_later_try
        """
        from courses.models import (
            CourseRun,
            CourseRunEnrollment,
            CourseUser,
            Test,
            TestRegistration,
        )

        # Get course tests
        tests = list(Test.objects.filter(course=self.course).order_by("running_number"))
        participant_ids = []

        # Scope participants if course_run is given
        if course_run is not None:
            participant_ids = list(
                CourseRunEnrollment.objects.filter(
                    course_run=course_run
                ).values_list("user_id", flat=True)
            )

        # Get all participant IDs for the course (excluding staff)
        if not participant_ids and course_run is not None:
            return []  # No participants enrolled in this run
        
        all_participants = CourseUser.objects.filter(
            course=self.course, is_participant=True
        ).exclude(user__is_staff=True).values_list("user_id", flat=True)

        if course_run is not None:
            participant_ids = [pid for pid in all_participants if pid in set(participant_ids)]
        else:
            participant_ids = list(all_participants)

        if not participant_ids:
            # Return zero counts for all tests
            return [
                {
                    "test_number": t.running_number,
                    "test_title": t.title,
                    "up_next": 0,
                    "second_or_later_try": 0,
                }
                for t in tests
            ]

        # Load all test registrations with results (excluding Demo runs)
        all_registrations = TestRegistration.objects.filter(
            test__course=self.course,
            user_id__in=participant_ids,
        ).exclude(
            test_date__course_run__status=CourseRun.Status.DEMO
        ).select_related("result", "test")

        # Build lookup: {user_id: {test_id: list of all registrations}}
        all_user_regs_lookup = {}
        for reg in all_registrations:
            uid = reg.user_id
            tid = reg.test_id
            if uid not in all_user_regs_lookup:
                all_user_regs_lookup[uid] = {}
            if tid not in all_user_regs_lookup[uid]:
                all_user_regs_lookup[uid][tid] = []
            all_user_regs_lookup[uid][tid].append(reg)

        # For each participant, find their next test and whether they have any failed sitting of it
        summary = {}
        for test in tests:
            summary[test.id] = {
                "test_number": test.running_number,
                "test_title": test.title,
                "up_next": 0,
                "second_or_later_try": 0,
            }

        for uid in participant_ids:
            user_regs = all_user_regs_lookup.get(uid, {})
            
            # Find next test (lowest numbered without a passing result)
            next_test_id = None
            for test in tests:
                regs_for_test = user_regs.get(test.id, [])
                has_passing_reg = any(
                    hasattr(r, "result") and r.result is not None 
                    and r.result.attended and r.result.passed is True
                    for r in regs_for_test
                )
                if not has_passing_reg:
                    next_test_id = test.id
                    break

            if next_test_id is not None:
                # Increment up_next count
                summary[next_test_id]["up_next"] += 1

                # Check if they have any failed sitting of this test
                regs_for_next = user_regs.get(next_test_id, [])
                has_failed_sitting = any(
                    hasattr(r, "result") and r.result is not None
                    and r.result.attended and r.result.passed is False
                    for r in regs_for_next
                )
                if has_failed_sitting:
                    summary[next_test_id]["second_or_later_try"] += 1

        return list(summary.values())

    def _get_user_pace(self, user):
        """Get the pace level for a user in this course."""
        from courses.models import CourseUser

        try:
            course_user = CourseUser.objects.get(
                user=user, course=self.course, is_participant=True
            )
            return course_user.pace
        except CourseUser.DoesNotExist:
            return "normal"

    def _get_runs_for_user(self, user):
        """Get course runs the user is enrolled in, ordered by sequence."""
        from courses.models import CourseRunEnrollment

        enrollments = CourseRunEnrollment.objects.filter(
            user=user, course_run__course=self.course
        ).select_related("course_run").order_by("sequence")

        return [e.course_run for e in enrollments]

    def _build_schedule(
        self,
        pace,
        user = None,
        runs = None,
    ):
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

        Returns:
            Dict mapping unit_id to due datetime
        """
        from courses.models import CourseRun, Unit

        # Determine which runs to use
        available_runs = []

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
        run_week_ranges = []  # (start_week, end_week, run)

        for run in available_runs:
            # Calculate actual weeks for this run (excluding excluded weeks)
            excluded_weeks = run.excluded_weeks or []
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
        week_to_date = {}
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

        schedule = {}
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
        progress,
        due_date,
        now,
    ):
        """
        Calculate the status for a single unit.

        Args:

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
        self, user, pace = None
    ):
        """
        Get status for all tests for a single user.

        Args:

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
        results = []

        for test in tests:
            registrations = getattr(test, "user_registrations", [])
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
        pace,
        user = None,
        runs = None,
    ):
        """
        Build test due dates based on pace level.

        Tests are due when their after_unit is due. This ensures tests
        are scheduled after the required content has been covered.

        Args:
            pace: 'marathon', 'normal', or 'sprint'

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
        schedule = {}
        for test in tests:
            after_unit_id = test.after_unit_id
            if after_unit_id in unit_schedule:
                schedule[test.id] = unit_schedule[after_unit_id]

        return schedule

    def _calculate_test_status(
        self,
        registration,
        due_date,
        now,
    ):
        """
        Calculate the status for a single test.

        Args:

        Returns:
            TestStatus enum value
        """
        result = None
        if registration and hasattr(registration, "result") and registration.result:
            result = registration.result

        # Attendance is authoritative. A test the student never registered for,
        # or one they were recorded absent from, is treated as "not taken": it
        # can fall due and become overdue, but it is never passed/failed/pending.
        not_taken = registration is None or (result is not None and not result.attended)

        if not_taken:
            if due_date is None or now < due_date:
                return TestStatus.NOT_YET_DUE
            return TestStatus.OVERDUE

        # Attended and a pass/fail decision has actually been recorded.
        if result is not None and result.attended and result.passed is not None:
            if result.passed:
                # Check if it was on time
                if due_date and registration.test_date.scheduled_at <= due_date:
                    return TestStatus.PASSED_ON_TIME
                return TestStatus.PASSED_LATE
            return TestStatus.FAILED

        # Registered or attended, but no pass/fail recorded yet. Never overdue.
        return TestStatus.REGISTERED_NOT_GRADED
