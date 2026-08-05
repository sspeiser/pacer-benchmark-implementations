from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import Enum
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.models import (
    Course,
    CourseRun,
    CourseRunEnrollment,
    CourseUser,
    Test,
    TestDate,
    TestRegistration,
    TestResult,
    Unit,
    UnitProgress,
    User,
)

BERLIN_TZ = ZoneInfo("Europe/Berlin")


class UnitStatus(Enum):
    NOT_YET_DUE = "not_yet_due"
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    BEHIND = "behind"
    COMPLETED = "completed"
    COMPLETED_LATE = "completed_late"

    @property
    def css_class(self) -> str:
        return {
            "not_yet_due": "status-grey",
            "not_started": "status-red",
            "in_progress": "status-blue",
            "behind": "status-yellow",
            "completed": "status-green",
            "completed_late": "status-green",
        }[self.value]

    @property
    def label(self) -> str:
        return {
            "not_yet_due": "Not yet due",
            "not_started": "Overdue",
            "in_progress": "In progress",
            "behind": "Behind schedule",
            "completed": "Completed",
            "completed_late": "Completed (late)",
        }[self.value]


class TestStatus(Enum):
    NOT_YET_DUE = "not_yet_due"
    OVERDUE = "overdue"
    REGISTERED_NOT_GRADED = "registered_not_graded"
    PASSED_ON_TIME = "passed_on_time"
    PASSED_LATE = "passed_late"
    FAILED = "failed"

    @property
    def css_class(self) -> str:
        return {
            "not_yet_due": "status-grey",
            "overdue": "status-red",
            "registered_not_graded": "status-registered",
            "passed_on_time": "status-passed",
            "passed_late": "status-passed",
            "failed": "status-failed",
        }[self.value]

    @property
    def label(self) -> str:
        return {
            "not_yet_due": "Not yet due",
            "overdue": "Overdue",
            "registered_not_graded": "Registered",
            "passed_on_time": "Passed",
            "passed_late": "Passed (late)",
            "failed": "Failed",
        }[self.value]


class ParticipantStatus(Enum):
    GREEN = "green"
    YELLOW = "yellow"
    RED = "red"

    @property
    def label(self) -> str:
        return {
            "green": "On track",
            "yellow": "Behind",
            "red": "At risk",
        }[self.value]

    @property
    def css_class(self) -> str:
        return f"status-{self.value}"


@dataclass
class UnitInfo:
    unit: Unit
    status: UnitStatus
    due_date: datetime | None
    progress: UnitProgress | None


@dataclass
class TestInfo:
    test: Test
    status: TestStatus
    due_date: datetime | None
    registration: TestRegistration | None
    result: TestResult | None
    available_dates: list[TestDate] = field(default_factory=list)


@dataclass
class ParticipantInfo:
    user_id: int
    email: str
    full_name: str
    pace: str
    overdue_units: int
    overdue_tests: int
    status: ParticipantStatus
    completed_units: int
    total_units: int
    passed_tests: int
    total_tests: int
    failed_tests: int = 0
    next_unit: str | None = None
    next_test: str | None = None
    course_runs_count: int = 1


class ProgressCalculator:
    def __init__(self, db: Session, course: Course) -> None:
        self.db = db
        self.course = course

    def _build_schedule(self, pace: str, runs: list[CourseRun]) -> dict[int, datetime]:
        """
        Build a mapping of unit_id -> due datetime (Sunday 23:59:59 Berlin time).

        Algorithm:
        1. numRequired = course.sprint/normal/marathon_course_runs based on pace
        2. Truncate runs list to numRequired
        3. For each run: excludedSet = json.loads(run.excluded_weeks);
           effectiveWeeks = run.weeks - len(excludedSet)
        4. Walk weeks per run, skip excluded, assign Sunday dates to overallWeek counter
        5. phantomWeeks: if len(runs) < numRequired, estimate from first run
        6. For unit i (0-indexed, N total):
           - sprint/normal: dueWeek = math.floor(i * projectedTotal / N) + 1
           - marathon: dueWeek = math.ceil((i+1) * projectedTotal / N)
        7. Return {unit.id: datetime(sunday, 23, 59, 59, tzinfo=BERLIN_TZ)}
        """
        num_required = {
            "sprint": self.course.sprint_course_runs,
            "normal": self.course.normal_course_runs,
            "marathon": self.course.marathon_course_runs,
        }.get(pace, self.course.normal_course_runs)

        # Truncate to required number of runs
        active_runs = runs[:num_required]

        # Build list of Sunday dates per overall week
        overall_week_sundays: list[date] = []

        for run in active_runs:
            try:
                excluded_set: set[int] = set(json.loads(run.excluded_weeks))
            except (json.JSONDecodeError, TypeError):
                excluded_set = set()

            run_start = run.start_date
            # Find the Monday of the first week
            week_start = run_start - timedelta(days=run_start.weekday())

            week_index = 0  # 1-based week within this run
            for _ in range(run.weeks + len(excluded_set) + 5):  # generous upper bound
                if len(overall_week_sundays) >= num_required * 52:
                    break
                week_index += 1
                if week_index in excluded_set:
                    week_start += timedelta(weeks=1)
                    continue
                # Sunday of this week
                sunday = week_start + timedelta(days=6)
                overall_week_sundays.append(sunday)
                week_start += timedelta(weeks=1)
                if week_index >= run.weeks:
                    break

        # Phantom weeks if fewer runs than required
        if len(active_runs) < num_required:
            # Estimate from first run
            phantom_per_run = 12  # default
            if runs:
                first_run = runs[0]
                try:
                    excluded = set(json.loads(first_run.excluded_weeks))
                except (json.JSONDecodeError, TypeError):
                    excluded = set()
                phantom_per_run = first_run.weeks - len(excluded)

            phantom_runs_needed = num_required - len(active_runs)
            # Start from where we left off
            if overall_week_sundays:
                last_sunday = overall_week_sundays[-1]
            else:
                last_sunday = date.today()

            for _ in range(phantom_runs_needed * phantom_per_run):
                last_sunday += timedelta(weeks=1)
                overall_week_sundays.append(last_sunday)

        projected_total = len(overall_week_sundays)
        if projected_total == 0:
            return {}

        units = self.course.units  # already ordered by running_number
        n = len(units)
        if n == 0:
            return {}

        schedule: dict[int, datetime] = {}
        for i, unit in enumerate(units):
            if pace == "marathon":
                due_week = math.ceil((i + 1) * projected_total / n)
            else:
                due_week = math.floor(i * projected_total / n) + 1

            # Clamp to available weeks
            due_week = min(due_week, len(overall_week_sundays))
            if due_week < 1:
                due_week = 1

            sunday = overall_week_sundays[due_week - 1]
            due_dt = datetime(sunday.year, sunday.month, sunday.day, 23, 59, 59, tzinfo=BERLIN_TZ)
            schedule[unit.id] = due_dt

        return schedule

    def _calculate_unit_status(
        self, progress: UnitProgress | None, due_date: datetime | None, now: datetime
    ) -> UnitStatus:
        if progress and progress.finished_at:
            finished = progress.finished_at
            if finished.tzinfo is None:
                finished = finished.replace(tzinfo=BERLIN_TZ)
            if due_date and finished > due_date:
                return UnitStatus.COMPLETED_LATE
            return UnitStatus.COMPLETED
        if progress and progress.started_at:
            if due_date and now > due_date:
                return UnitStatus.BEHIND
            return UnitStatus.IN_PROGRESS
        if due_date is None or now < due_date:
            return UnitStatus.NOT_YET_DUE
        return UnitStatus.NOT_STARTED

    def _calculate_test_status(
        self,
        test: Test,
        due_date: datetime | None,
        registration: TestRegistration | None,
        result: TestResult | None,
        now: datetime,
    ) -> TestStatus:
        if result:
            if result.passed:
                if due_date and registration and registration.test_date.scheduled_at > due_date:
                    return TestStatus.PASSED_LATE
                return TestStatus.PASSED_ON_TIME
            return TestStatus.FAILED
        if registration:
            return TestStatus.REGISTERED_NOT_GRADED
        if due_date is None or now < due_date:
            return TestStatus.NOT_YET_DUE
        return TestStatus.OVERDUE

    # ---- Cross-run test aggregation helpers ----

    def _get_all_past_enrolled_runs(
        self, user_id: int, exclude_demo: bool = False
    ) -> list[CourseRun]:
        """Get all course runs this user has ever been enrolled in for this course."""
        query = (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user_id,
                CourseRun.course_id == self.course.id,
            )
        )
        if exclude_demo:
            query = query.filter(CourseRun.status != "demo")
        enrollments = query.all()
        return [e.course_run for e in enrollments]

    def _aggregate_registrations_by_test(
        self, user_id: int, enrolled_run_ids: list[int], exclude_demo: bool = False
    ) -> dict[int, TestRegistration]:
        """Aggregate test registrations by test id across ALL course runs.

        A participant's test results survive enrollment changes (e.g. being
        moved to another run), so we query registrations against all test dates
        in the course, not just those of currently enrolled runs.

        When exclude_demo=True, filters out registrations from Demo-run test dates.
        """
        q = (
            self.db.query(TestRegistration)
            .join(TestRegistration.test_date)
            .join(TestDate.course_run)
            .filter(
                TestRegistration.user_id == user_id,
                CourseRun.course_id == self.course.id,
            )
        )
        if exclude_demo:
            q = q.filter(CourseRun.status != "demo")
        registrations = q.all()

        # Aggregate by test_id — keep the best registration
        reg_by_test: dict[int, TestRegistration] = {}
        for reg in registrations:
            existing = reg_by_test.get(reg.test_id)
            if not existing:
                reg_by_test[reg.test_id] = reg
            else:
                # Prefer a registration with a passing result
                existing_passed = (
                    existing.result is not None and existing.result.passed is True
                )
                new_passed = (
                    reg.result is not None and reg.result.passed is True
                )
                if new_passed and not existing_passed:
                    reg_by_test[reg.test_id] = reg
                elif existing_passed != new_passed:
                    pass  # keep existing (it has the pass)
                else:
                    # Same result status — keep latest registration
                    if reg.registered_at > existing.registered_at:
                        reg_by_test[reg.test_id] = reg

        return reg_by_test

    def _count_cross_run_tests(
        self, user_id: int, enrolled_run_ids: list[int], exclude_demo: bool = False
    ) -> tuple[int, int]:
        """Count passed and failed tests across all past enrolled runs.

        Returns (passed_count, failed_count).
        A test is 'passed' if any registration has a passing result.
        A test is 'failed' if there's a recorded result but no pass.
        """
        reg_by_test = self._aggregate_registrations_by_test(
            user_id, enrolled_run_ids, exclude_demo=exclude_demo
        )

        passed = 0
        failed = 0
        for reg in reg_by_test.values():
            if reg.result:
                if reg.result.passed is True:
                    passed += 1
                elif reg.result.passed is False:
                    failed += 1

        return passed, failed

    # ---- Public methods ----

    def get_unit_progress_for_user(self, user_id: int) -> list[UnitInfo]:
        """Return UnitInfo list for a participant."""
        now = datetime.now(tz=BERLIN_TZ)

        # Get enrollments and their runs
        enrollments = (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user_id,
                CourseRun.course_id == self.course.id,
            )
            .order_by(CourseRunEnrollment.sequence)
            .all()
        )
        runs = [e.course_run for e in enrollments]

        # Get the user's pace from CourseUser
        cu = (
            self.db.query(CourseUser)
            .filter(CourseUser.user_id == user_id, CourseUser.course_id == self.course.id)
            .first()
        )
        pace = cu.pace if cu else "normal"

        schedule = self._build_schedule(pace, runs)

        # Fetch all unit progress for user
        unit_progress_map: dict[int, UnitProgress] = {}
        if self.course.units:
            unit_ids = [u.id for u in self.course.units]
            records = (
                self.db.query(UnitProgress)
                .filter(UnitProgress.user_id == user_id, UnitProgress.unit_id.in_(unit_ids))
                .all()
            )
            unit_progress_map = {r.unit_id: r for r in records}

        result = []
        for unit in self.course.units:
            due_date = schedule.get(unit.id)
            progress = unit_progress_map.get(unit.id)
            status = self._calculate_unit_status(progress, due_date, now)
            result.append(UnitInfo(unit=unit, status=status, due_date=due_date, progress=progress))

        return result

    def get_test_progress_for_user(self, user_id: int) -> list[TestInfo]:
        """Return TestInfo list for a participant — aggregated across ALL runs."""
        now = datetime.now(tz=BERLIN_TZ)

        # Get ALL past enrollments (across all runs the user ever joined)
        all_enrolled_runs = self._get_all_past_enrolled_runs(user_id, exclude_demo=False)
        all_enrolled_run_ids = [r.id for r in all_enrolled_runs]

        # Current non-Demo enrollments for schedule computation and available dates
        current_enrollments = (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user_id,
                CourseRun.course_id == self.course.id,
            )
            .order_by(CourseRunEnrollment.sequence)
            .all()
        )
        current_runs = [e.course_run for e in current_enrollments]
        current_enrolled_run_ids = [r.id for r in current_runs]

        cu = (
            self.db.query(CourseUser)
            .filter(CourseUser.user_id == user_id, CourseUser.course_id == self.course.id)
            .first()
        )
        pace = cu.pace if cu else "normal"
        unit_schedule = self._build_schedule(pace, current_runs if current_runs else [])

        # Cross-run aggregation: best registration per test across ALL past runs
        reg_by_test = self._aggregate_registrations_by_test(user_id, all_enrolled_run_ids)

        # Available test dates per test (for currently enrolled non-Demo runs only)
        all_test_dates: dict[int, list[TestDate]] = {}
        if current_enrolled_run_ids and self.course.tests:
            for t in self.course.tests:
                dates = (
                    self.db.query(TestDate)
                    .filter(
                        TestDate.course_run_id.in_(current_enrolled_run_ids),
                        TestDate.test_id == t.id,
                    )
                    .order_by(TestDate.scheduled_at)
                    .all()
                )
                all_test_dates[t.id] = dates

        result = []
        for test in self.course.tests:
            due_date = unit_schedule.get(test.after_unit_id) if test.after_unit_id else None
            registration = reg_by_test.get(test.id)
            test_result = registration.result if registration else None
            status = self._calculate_test_status(test, due_date, registration, test_result, now)
            available = all_test_dates.get(test.id, [])
            result.append(
                TestInfo(
                    test=test,
                    status=status,
                    due_date=due_date,
                    registration=registration,
                    result=test_result,
                    available_dates=available,
                )
            )

        return result

    def _compute_participant_info(
        self,
        user_id: int,
        pace: str,
        runs: list[CourseRun],
        course_runs_count: int = 1,
        include_demo_results: bool = False,
    ) -> ParticipantInfo:
        """Compute participant progress info given a set of runs to base the schedule on."""
        user = (
            self.db.query(User)
            .filter(User.id == user_id)
            .first()
        )
        assert user is not None

        unit_infos = self._get_unit_progress_for_user_and_runs(user_id, runs, pace)

        # Cross-run test aggregation: use ALL past enrollments for this course.
        # For non-Demo run overviews, exclude Demo run registrations from counts.
        all_past_runs = self._get_all_past_enrolled_runs(
            user_id, exclude_demo=not include_demo_results
        )
        all_past_run_ids = [r.id for r in all_past_runs]

        # Use cross-run counts for passed/failed tests
        passed_tests, failed_tests = self._count_cross_run_tests(
            user_id, all_past_run_ids, exclude_demo=not include_demo_results
        )

        # Build test info list using the schedule's runs for due dates,
        # but cross-run aggregated registrations for pass/fail status
        reg_by_test = self._aggregate_registrations_by_test(
            user_id, all_past_run_ids, exclude_demo=not include_demo_results
        )

        test_infos_list: list[TestInfo] = []
        now = datetime.now(tz=BERLIN_TZ)
        unit_schedule = self._build_schedule(pace, runs)
        for test in self.course.tests:
            due_date = unit_schedule.get(test.after_unit_id) if test.after_unit_id else None
            registration = reg_by_test.get(test.id)
            test_result = registration.result if registration else None
            status = self._calculate_test_status(test, due_date, registration, test_result, now)
            test_infos_list.append(
                TestInfo(
                    test=test,
                    status=status,
                    due_date=due_date,
                    registration=registration,
                    result=test_result,
                    available_dates=[],
                )
            )

        overdue_units = sum(
            1
            for ui in unit_infos
            if ui.status in (UnitStatus.NOT_STARTED, UnitStatus.BEHIND)
        )
        overdue_tests = sum(
            1 for ti in test_infos_list if ti.status == TestStatus.OVERDUE
        )
        completed_units = sum(
            1
            for ui in unit_infos
            if ui.status in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE)
        )

        # Next unit: first non-completed unit
        next_unit: str | None = None
        for ui in unit_infos:
            if ui.status not in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE):
                next_unit = ui.unit.title
                break

        # Next test: first test without a passing result
        next_test: str | None = None
        for ti in test_infos_list:
            if ti.status not in (TestStatus.PASSED_ON_TIME, TestStatus.PASSED_LATE):
                next_test = ti.test.title
                break

        if overdue_units >= 4 or overdue_tests >= 2:
            participant_status = ParticipantStatus.RED
        elif overdue_units >= 2 or overdue_tests >= 1:
            participant_status = ParticipantStatus.YELLOW
        else:
            participant_status = ParticipantStatus.GREEN

        return ParticipantInfo(
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            pace=pace,
            overdue_units=overdue_units,
            overdue_tests=overdue_tests,
            status=participant_status,
            completed_units=completed_units,
            total_units=len(unit_infos),
            passed_tests=passed_tests,
            total_tests=len(self.course.tests),
            failed_tests=failed_tests,
            next_unit=next_unit,
            next_test=next_test,
            course_runs_count=course_runs_count,
        )

    def _get_unit_progress_for_user_and_runs(
        self,
        user_id: int,
        runs: list[CourseRun],
        pace: str,
    ) -> list[UnitInfo]:
        """Return UnitInfo list for a participant, scoped to specific runs."""
        now = datetime.now(tz=BERLIN_TZ)

        schedule = self._build_schedule(pace, runs)

        unit_progress_map: dict[int, UnitProgress] = {}
        if self.course.units:
            unit_ids = [u.id for u in self.course.units]
            records = (
                self.db.query(UnitProgress)
                .filter(UnitProgress.user_id == user_id, UnitProgress.unit_id.in_(unit_ids))
                .all()
            )
            unit_progress_map = {r.unit_id: r for r in records}

        result = []
        for unit in self.course.units:
            due_date = schedule.get(unit.id)
            progress = unit_progress_map.get(unit.id)
            status = self._calculate_unit_status(progress, due_date, now)
            result.append(UnitInfo(unit=unit, status=status, due_date=due_date, progress=progress))

        return result

    def _get_test_progress_for_user_and_runs(
        self,
        user_id: int,
        runs: list[CourseRun],
        pace: str,
    ) -> list[TestInfo]:
        """Return TestInfo list for a participant, using cross-run aggregation."""
        now = datetime.now(tz=BERLIN_TZ)

        # Cross-run aggregation across ALL past enrollments (for this course)
        all_past_runs = self._get_all_past_enrolled_runs(user_id, exclude_demo=False)
        all_past_run_ids = [r.id for r in all_past_runs]

        unit_schedule = self._build_schedule(pace, runs)
        current_enrolled_run_ids = [r.id for r in runs]

        # Aggregate registrations across ALL past runs
        reg_by_test = self._aggregate_registrations_by_test(user_id, all_past_run_ids)

        # Available test dates per test (for the schedule's runs only)
        all_test_dates: dict[int, list[TestDate]] = {}
        if current_enrolled_run_ids and self.course.tests:
            for t in self.course.tests:
                dates = (
                    self.db.query(TestDate)
                    .filter(
                        TestDate.course_run_id.in_(current_enrolled_run_ids),
                        TestDate.test_id == t.id,
                    )
                    .order_by(TestDate.scheduled_at)
                    .all()
                )
                all_test_dates[t.id] = dates

        result = []
        for test in self.course.tests:
            due_date = unit_schedule.get(test.after_unit_id) if test.after_unit_id else None
            registration = reg_by_test.get(test.id)
            test_result = registration.result if registration else None
            status = self._calculate_test_status(test, due_date, registration, test_result, now)
            available = all_test_dates.get(test.id, [])
            result.append(
                TestInfo(
                    test=test,
                    status=status,
                    due_date=due_date,
                    registration=registration,
                    result=test_result,
                    available_dates=available,
                )
            )

        return result

    # ---- Participant counting helper ----

    def _count_non_demo_enrollments_for_run(
        self, course_run: CourseRun
    ) -> int:
        """Count enrollments for a run, excluding staff users and Demo-run enrollments.

        For non-Demo runs, excludes staff-role participants.
        For Demo runs, counts all enrollments (the Demo exclusion is about not
        leaking into other runs' figures).
        """
        query = (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.user)
            .filter(CourseRunEnrollment.course_run_id == course_run.id)
        )
        if course_run.status != "demo":
            query = query.filter(User.is_staff == False)  # noqa: E712
        return query.count()

    def _get_course_runs_count(
        self, user_id: int
    ) -> int:
        """Count how many runs a user is enrolled in for this course (all statuses)."""
        return (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user_id,
                CourseRun.course_id == self.course.id,
            )
            .count()
        )

    def get_participant_overview(self) -> list[ParticipantInfo]:
        """Return overview of all participants for instructor dashboard."""
        course_users = (
            self.db.query(CourseUser)
            .join(CourseUser.user)
            .filter(
                CourseUser.course_id == self.course.id,
                CourseUser.is_participant == True,  # noqa: E712
                User.is_staff == False,  # noqa: E712 — exclude staff-role users
            )
            .all()
        )

        participants = []
        for cu in course_users:
            enrollments = (
                self.db.query(CourseRunEnrollment)
                .join(CourseRunEnrollment.course_run)
                .filter(
                    CourseRunEnrollment.user_id == cu.user_id,
                    CourseRun.course_id == self.course.id,
                )
                .order_by(CourseRunEnrollment.sequence)
                .all()
            )
            runs = [e.course_run for e in enrollments]

            course_runs_count = self._get_course_runs_count(cu.user_id)

            participants.append(
                self._compute_participant_info(
                    cu.user_id, cu.pace, runs,
                    course_runs_count=course_runs_count,
                )
            )

        return participants

    def get_participant_overview_for_run(
        self,
        course_run: CourseRun,
    ) -> list[ParticipantInfo]:
        """Return overview of participants enrolled in a specific course run.

        - For non-Demo runs: excludes staff users and participants ONLY enrolled
          via Demo runs (no genuine enrollment in this run or another non-Demo run).
        - Uses cross-run test aggregation (by test number) for pass/fail counts.
        - Each participant's Course runs count shows total enrollments across all runs.
        """
        enrollment_query = (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.user)
            .filter(CourseRunEnrollment.course_run_id == course_run.id)
        )
        # Exclude staff from non-Demo runs; show all on Demo runs
        if course_run.status != "demo":
            enrollment_query = enrollment_query.filter(
                User.is_staff == False  # noqa: E712
            )
        enrollments = enrollment_query.order_by(CourseRunEnrollment.enrolled_at).all()

        participants = []
        for enrollment in enrollments:
            # Find the user's pace
            cu = (
                self.db.query(CourseUser)
                .filter(
                    CourseUser.user_id == enrollment.user_id,
                    CourseUser.course_id == self.course.id,
                )
                .first()
            )
            pace = cu.pace if cu else "normal"

            # Find ALL of this user's enrollments for schedule computation
            all_user_enrollments = (
                self.db.query(CourseRunEnrollment)
                .join(CourseRunEnrollment.course_run)
                .filter(
                    CourseRunEnrollment.user_id == enrollment.user_id,
                    CourseRun.course_id == self.course.id,
                )
                .order_by(CourseRunEnrollment.sequence)
                .all()
            )
            runs = [e.course_run for e in all_user_enrollments]

            # Count total runs this user is enrolled in (for the "Course runs" column)
            course_runs_count = self._get_course_runs_count(enrollment.user_id)

            # For non-Demo run overviews, exclude Demo-run test registrations
            # from progress counts. For Demo runs, include everything.
            include_demo_results = course_run.status == "demo"

            participants.append(
                self._compute_participant_info(
                    enrollment.user_id, pace, runs,
                    course_runs_count=course_runs_count,
                    include_demo_results=include_demo_results,
                )
            )

        return participants
