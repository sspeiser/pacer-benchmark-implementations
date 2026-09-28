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

from django.db.models import Prefetch, Count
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
        tests_failed,
        next_unit_number,
        next_unit_title,
        next_test_number,
        next_test_title,
        overdue_units,
        overdue_tests,
        status,
        # New fields for richer per-student metrics
        total_test_failures=0,
        open_failures=None,
        days_since_last_attended=None,
        has_future_registration=False,
        next_test_obj=None,  # The actual Test object for next test (used internally)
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
        self.tests_failed = tests_failed
        self.next_unit_number = next_unit_number
        self.next_unit_title = next_unit_title
        self.next_test_number = next_test_number
        self.next_test_title = next_test_title
        self.overdue_units = overdue_units
        self.overdue_tests = overdue_tests
        self.status = status
        # New metrics
        self.total_test_failures = total_test_failures
        self.open_failures = open_failures
        self.days_since_last_attended = days_since_last_attended
        self.has_future_registration = has_future_registration
        self.next_test_obj = next_test_obj  # Used for building summary, not displayed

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


def _choose_registration(existing, candidate):
    """
    Choose which registration to keep when aggregating results across runs.
    
    Prefer: passed > failed > no result
    Among same status, prefer most recent.
    """
    existing_result = getattr(existing, "result", None)
    candidate_result = getattr(candidate, "result", None)
    
    # If candidate has no result, keep existing (which might have a result)
    if candidate_result is None:
        return False
    
    # If existing has no result, take candidate
    if existing_result is None:
        return True
    
    # Both have results - prefer passed over failed
    existing_passed = existing_result.passed
    candidate_passed = candidate_result.passed
    
    if candidate_passed and not existing_passed:
        return True
    if existing_passed and not candidate_passed:
        return False
    
    # Same status (both passed or both failed) - prefer most recent
    if candidate_result.recorded_at > existing_result.recorded_at:
        return True
    
    return False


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

    def get_instructor_overview(self):
        """
        Get comprehensive overview data for all participants.

        Returns data for the instructor overview table including:
        - Unit and test completion counts and percentages
        - Failed test count
        - Earliest course run enrolled
        - Next unit and test
        - Overall status (green/yellow/red)

        Excludes staff-role users (Requirement 6).

        Returns:
            List of ParticipantOverviewRow sorted by participant name
        """
        from courses.models import (
            CourseRunEnrollment,
            CourseUser,
            Test,
            TestRegistration,
            Unit,
            UnitProgress,
        )
        from courses.models import CourseRun

        # Get all participants, excluding staff (Requirement 6)
        participants = (
            CourseUser.objects.filter(
                course=self.course, is_participant=True, user__is_staff=False
            )
            .select_related("user")
            .order_by("user__last_name", "user__first_name", "user__username")
        )

        if not participants:
            return []

        participant_ids = [p.user_id for p in participants]

        # Get all enrollments for all participants (excluding Demo)
        enrollments = (
            CourseRunEnrollment.objects.filter(
                course_run__course=self.course, user_id__in=participant_ids
            )
            .exclude(course_run__status=CourseRun.Status.DEMO)
            .select_related("course_run")
            .order_by("user_id", "sequence")
        )

        # Group runs by user
        user_runs_map = {}
        for enrollment in enrollments:
            if enrollment.user_id not in user_runs_map:
                user_runs_map[enrollment.user_id] = []
            user_runs_map[enrollment.user_id].append(enrollment.course_run)

        # Count course runs per participant (excluding Demo runs)
        all_enrollments_qs = (
            CourseRunEnrollment.objects.filter(
                user_id__in=participant_ids,
                course_run__course=self.course,
            )
            .exclude(course_run__status=CourseRun.Status.DEMO)
        )
        course_runs_count_map = (
            all_enrollments_qs.values("user_id")
            .annotate(count=Count("id"))
            .values_list("user_id", "count")
        )
        course_runs_count = dict(course_runs_count_map)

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

        # Batch load all test registrations with results across ALL runs
        all_registrations = TestRegistration.objects.filter(
            test__course=self.course,
            user_id__in=participant_ids,
        ).select_related("result", "test", "test_date")

        # Build lookups for test data - aggregate by test ID across all runs
        registration_lookup = {}
        for reg in all_registrations:
            if reg.user_id not in registration_lookup:
                registration_lookup[reg.user_id] = {}
            
            test_id = reg.test_id
            existing = registration_lookup[reg.user_id].get(test_id)
            
            # Use helper to choose best result (passed > failed, most recent otherwise)
            if existing is None:
                registration_lookup[reg.user_id][test_id] = reg
            elif _choose_registration(existing, reg):
                registration_lookup[reg.user_id][test_id] = reg

        # Build schedules cache
        schedule_cache = {}
        test_schedule_cache = {}
        now = timezone.now()

        results = []

        for participant in participants:
            user = participant.user
            pace = participant.pace or "normal"

            # Get user specific runs (excluding Demo)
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

            # Calculate test stats - aggregated across ALL runs
            tests_completed = 0
            tests_due = 0
            tests_failed = 0
            overdue_tests = 0
            next_test_number = None
            next_test_title = None

            user_registrations = registration_lookup.get(user.id, {})

            for test in tests:
                due_date = test_schedule.get(test.id)
                reg = user_registrations.get(test.id)

                is_passed = reg and hasattr(reg, "result") and reg.result and reg.result.passed
                # Per requirement 1: Failed = attended AND graded as fail
                is_failed = reg and hasattr(reg, "result") and reg.result \
                    and reg.result.passed == False and reg.result.attended

                if is_failed:
                    tests_failed += 1

                # Count due tests
                if due_date and due_date <= now:
                    tests_due += 1
                    if is_passed:
                        tests_completed += 1
                    elif not reg:
                        # Not registered and overdue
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

            results.append(
                ParticipantOverviewRow(
                    user_id=user.id,
                    username=user.username,
                    first_name=user.first_name,
                    last_name=user.last_name,
                    email=user.email,
                    pace=pace,
                    earliest_course_run=earliest_run_title,
                    course_runs_count=course_runs_count.get(user.id, 0),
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

    def get_instructor_overview_for_run(self, course_run_id):
        """
        Get comprehensive overview data for participants enrolled in a specific run.

        Same as get_instructor_overview but only for participants enrolled in the
        given course run. Progress is aggregated by test number across ALL runs
        the participant has ever been enrolled in (Requirement 2).

        Excludes:
        - Staff-role users (Requirement 6)
        - Demo run enrollments (Requirement 6)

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

        # Get the target course run
        target_run = CourseRun.objects.get(id=course_run_id)

        # If this is a Demo run, include only enrollments in Demo runs
        # For non-Demo runs, exclude any enrollment made through a Demo run
        if target_run.status == CourseRun.Status.DEMO:
            # For Demo runs, show participants enrolled via Demo runs only
            demo_enrollments = CourseRunEnrollment.objects.filter(
                course_run_id=course_run_id,
                course_run__status=CourseRun.Status.DEMO,
            )
            eligible_user_ids = set(e.user_id for e in demo_enrollments)
        else:
            # For non-Demo runs, exclude users who are ONLY enrolled via Demo runs
            # but INCLUDE users who have at least one non-Demo enrollment
            all_enrollments_for_run = CourseRunEnrollment.objects.filter(
                course_run_id=course_run_id
            )
            eligible_user_ids = set(e.user_id for e in all_enrollments_for_run)

        if not eligible_user_ids:
            return []

        # Get full participant info for these users, excluding staff
        participants = (
            CourseUser.objects.filter(
                course=self.course, is_participant=True, 
                user_id__in=eligible_user_ids,
                user__is_staff=False  # Exclude staff-role users (Requirement 6)
            )
            .select_related("user")
            .order_by("user__last_name", "user__first_name", "user__username")
        )

        if not participants:
            return []

        participant_ids = [p.user_id for p in participants]

        # Count course runs per participant (across ALL runs, excluding Demo)
        # For non-Demo overview: count non-Demo enrollments only
        # For Demo overview: include Demo enrollments
        if target_run.status == CourseRun.Status.DEMO:
            course_runs_qs = CourseRunEnrollment.objects.filter(
                user_id__in=participant_ids,
                course_run__course=self.course,
            )
        else:
            course_runs_qs = CourseRunEnrollment.objects.filter(
                user_id__in=participant_ids,
                course_run__course=self.course,
            ).exclude(course_run__status=CourseRun.Status.DEMO)
        
        course_runs_count_map = (
            course_runs_qs.values("user_id")
            .annotate(count=Count("id"))
            .values_list("user_id", "count")
        )
        course_runs_count = dict(course_runs_count_map)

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

        # Batch load ALL test registrations with results across ALL runs (Requirement 2)
        # This aggregates results by test number regardless of which run they're in
        all_registrations = TestRegistration.objects.filter(
            test__course=self.course,
            user_id__in=participant_ids,
        ).select_related("result", "test", "test_date")

        # Build lookups for test data - aggregate by test ID across all runs
        # For each (user, test), keep the best result (passed > failed, or most recent)
        registration_lookup = {}
        for reg in all_registrations:
            if reg.user_id not in registration_lookup:
                registration_lookup[reg.user_id] = {}
            
            test_id = reg.test_id
            existing = registration_lookup[reg.user_id].get(test_id)
            
            # Determine which result to keep (aggregate by test number)
            # Prefer: passed > failed > no result
            # Among same status, prefer most recent
            if existing is None:
                registration_lookup[reg.user_id][test_id] = reg
            else:
                # Compare results using helper logic below
                should_replace = _choose_registration(existing, reg)
                if should_replace:
                    registration_lookup[reg.user_id][test_id] = reg

        # Build lookup for ALL registrations per user (for counting total failures,
        # open failures, last attended, and future registrations)
        all_registrations_by_user = {}
        for reg in all_registrations:
            if reg.user_id not in all_registrations_by_user:
                all_registrations_by_user[reg.user_id] = []
            all_registrations_by_user[reg.user_id].append(reg)

        # Build schedules cache - use only the target run's schedule for due dates
        schedule_cache = {}
        test_schedule_cache = {}
        now = timezone.now()

        results = []

        for participant in participants:
            user = participant.user
            pace = participant.pace or "normal"

            # Use only this specific run for schedule calculation (due dates)
            runs = [target_run]
            run_ids = tuple(r.id for r in runs)
            cache_key = (pace, run_ids)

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

                if due_date and due_date <= now:
                    units_due += 1
                    if is_finished:
                        units_completed += 1
                    else:
                        overdue_units += 1

                if not is_finished and next_unit_number is None:
                    next_unit_number = unit.running_number
                    next_unit_title = unit.title

            # Calculate test stats - aggregated across ALL runs (Requirement 2)
            tests_completed = 0
            tests_due = 0
            tests_failed = 0  # Distinct tests with latest attempt failed (for status calc)
            overdue_tests = 0
            next_test_number = None
            next_test_title = None
            next_test_obj = None

            user_registrations = registration_lookup.get(user.id, {})

            for test in tests:
                due_date = test_schedule.get(test.id)
                reg = user_registrations.get(test.id)

                is_passed = reg and hasattr(reg, "result") and reg.result and reg.result.passed
                # Per requirement 1: Failed = attended AND graded as fail
                is_failed = reg and hasattr(reg, "result") and reg.result \
                    and reg.result.passed == False and reg.result.attended

                if is_failed:
                    tests_failed += 1

                if due_date and due_date <= now:
                    tests_due += 1
                    if is_passed:
                        tests_completed += 1
                    elif not reg:
                        overdue_tests += 1

                if not is_passed and next_test_number is None:
                    next_test_number = test.running_number
                    next_test_title = test.title
                    next_test_obj = test

            # Calculate new metrics from ALL registrations (not aggregated)
            all_user_regs = all_registrations_by_user.get(user.id, [])

            # Total test failures: count ALL failed sittings across all tests and runs
            total_test_failures = 0
            for reg in all_user_regs:
                if hasattr(reg, "result") and reg.result:
                    r = reg.result
                    if r.attended and r.passed == False:
                        total_test_failures += 1

            # Open failures: failed sittings of their NEXT test specifically
            open_failures = None
            if next_test_obj is not None:
                open_failures = 0
                for reg in all_user_regs:
                    if reg.test_id == next_test_obj.id:
                        if hasattr(reg, "result") and reg.result:
                            r = reg.result
                            if r.attended and r.passed == False:
                                open_failures += 1
            # If no next test (passed everything), open_failures stays None

            # Days since last attended: find most recent test_date.scheduled_at where attended=True
            days_since_last_attended = None
            last_attended_date = None
            for reg in all_user_regs:
                if hasattr(reg, "result") and reg.result:
                    r = reg.result
                    if r.attended:
                        if last_attended_date is None or reg.test_date.scheduled_at > last_attended_date:
                            last_attended_date = reg.test_date.scheduled_at
            if last_attended_date is not None:
                delta = now - last_attended_date
                days_since_last_attended = delta.days

            # Has future registration: any registration with scheduled_at > now
            has_future_registration = False
            for reg in all_user_regs:
                if reg.test_date.scheduled_at > now:
                    has_future_registration = True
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
                    earliest_course_run=target_run.title,
                    course_runs_count=course_runs_count.get(user.id, 0),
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
                    has_future_registration=has_future_registration,
                    next_test_obj=next_test_obj,
                )
            )

        return results

    def get_next_test_summary(self, participants):
        """
        Build the next-test summary for this run's participants.

        Returns a list of dicts, one per test in the course, with:
        - test: the Test object
        - up_next: how many participants have this test as their next test
        - second_or_later_try: how many of those up_next have failed this test before

        Args:
            participants: list of ParticipantOverviewRow from get_instructor_overview_for_run

        Returns:
            List of summary dicts, one per test in course order (including zero counts)
        """
        from courses.models import Test

        tests = list(Test.objects.filter(course=self.course).order_by("running_number"))

        # Initialize all tests with zero counts
        summary = []
        for test in tests:
            summary.append({
                "test": test,
                "up_next": 0,
                "second_or_later_try": 0,
            })

        # Count participants whose next test is this test
        for p in participants:
            if p.next_test_obj is not None:
                for s in summary:
                    if s["test"].id == p.next_test_obj.id:
                        s["up_next"] += 1
                        # If they have open failures (failed this test before), count as 2nd+ try
                        if p.open_failures is not None and p.open_failures > 0:
                            s["second_or_later_try"] += 1
                        break

        return summary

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

        Status rules (per specification):
        - Passed: Attended, passing result recorded
        - Failed: Attended AND failing result recorded — and ONLY in this case
        - Overdue: Past due date, never registered OR recorded absent
        - Not yet due: Before due date, not yet resolved
        - Pending grade (REGISTERED_NOT_GRADED): Registered or attended, no pass/fail recorded yet
          (never shows as Failed or Overdue, even after due date passes)
        """
        if not registration:
            # Not registered - check if overdue
            if due_date is None:
                return TestStatus.NOT_YET_DUE
            if now < due_date:
                return TestStatus.NOT_YET_DUE
            return TestStatus.OVERDUE

        # Check if result exists and was graded (pass/fail recorded)
        if hasattr(registration, "result") and registration.result:
            result = registration.result
            
            # A test is Failed ONLY when attended AND failing result was recorded
            # Attendance is authoritative per requirement 2
            if result.passed == True:
                # Check if it was on time
                if due_date and registration.test_date.scheduled_at <= due_date:
                    return TestStatus.PASSED_ON_TIME
                return TestStatus.PASSED_LATE
            elif result.passed == False and result.attended == True:
                # Failed: attended AND graded as fail (requirement 1)
                return TestStatus.FAILED
            elif result.passed is None:
                # No pass/fail recorded yet — awaiting grade, never failed or overdue
                return TestStatus.REGISTERED_NOT_GRADED
            else:
                # Passed == False but attended == False: absence is not failure (requirement 2)
                # Treat as "not taken" — check due date for Overdue
                if due_date is None:
                    return TestStatus.NOT_YET_DUE
                if now < due_date:
                    return TestStatus.NOT_YET_DUE
                return TestStatus.OVERDUE

        # No result recorded at all — registered but awaiting grade
        # Per requirement 3: not-yet-graded is never Failed or Overdue
        return TestStatus.REGISTERED_NOT_GRADED
