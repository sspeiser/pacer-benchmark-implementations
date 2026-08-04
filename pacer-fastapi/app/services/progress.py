from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from enum import Enum
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.models import (
    Course,
    CourseRun,
    CourseRunEnrollment,
    LearningGoal,
    LearningGoalProgress,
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
    next_unit: str = "—"
    next_test: str = "—"
    course_runs_count: int = 1


class ProgressCalculator:
    def __init__(self, db: Session, course: Course) -> None:
        self.db = db
        self.course = course

    def _get_user_active_nondemo_enrollments(
        self, user_id: int
    ) -> list[CourseRunEnrollment]:
        """Get active (non-removed) enrollments in non-Demo runs for a user.

        Returns enrollments that count toward progression figures: active
        (is_active IS NOT FALSE) and in non-Demo runs. Excludes staff users'
        enrollments at the caller level.
        """
        return (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user_id,
                CourseRun.course_id == self.course.id,
                CourseRun.status != "demo",
                CourseRunEnrollment.is_active.isnot(False),  # noqa: E712
            )
            .all()
        )

    def _get_user_all_historical_enrollments(
        self, user_id: int
    ) -> list[CourseRunEnrollment]:
        """Get all historical enrollments (active and inactive) in non-Demo runs.

        Used for cross-run test result aggregation: results from previously
        enrolled runs still count toward course progress after a move.
        """
        return (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user_id,
                CourseRun.course_id == self.course.id,
                CourseRun.status != "demo",
            )
            .all()
        )

    def _aggregate_test_results_for_user(
        self, user_id: int
    ) -> dict[int, bool | None]:
        """Aggregate test results by test number across all historical non-Demo enrollments.

        Returns a dict mapping test.running_number to the best result:
        True if any result passed, False if any result failed (and none passed),
        None if no results exist.
        """
        enrollments = self._get_user_all_historical_enrollments(user_id)
        if not enrollments:
            return {}

        enrolled_run_ids = {e.course_run_id for e in enrollments}

        # Get all test dates for enrolled runs
        test_dates = (
            self.db.query(TestDate)
            .filter(
                TestDate.course_run_id.in_(enrolled_run_ids),
                TestDate.test_id.isnot(None),
            )
            .all()
        )
        test_date_ids = {td.id for td in test_dates}

        # Get all registrations for those test dates
        regs = (
            self.db.query(TestRegistration)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_date_id.in_(test_date_ids),
            )
            .all()
        )

        # Aggregate by test running_number: best result wins
        results_by_test_num: dict[int, bool | None] = {}
        for reg in regs:
            if reg.test and reg.result:
                test_num = reg.test.running_number
                passed = reg.result.passed
                if passed is True:
                    # Passed is the best result – takes priority over failed
                    results_by_test_num[test_num] = True
                elif passed is False and results_by_test_num.get(test_num) is not True:
                    # Failed only counts if no pass exists
                    results_by_test_num[test_num] = False

        return results_by_test_num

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

    def get_unit_progress_for_user(self, user_id: int) -> list[UnitInfo]:
        """Return UnitInfo list for a participant.

        Uses active non-Demo enrollments for schedule calculation (R6).
        """
        now = datetime.now(tz=BERLIN_TZ)

        # Get active non-Demo enrollments and their runs
        enrollments = self._get_user_active_nondemo_enrollments(user_id)
        runs = [e.course_run for e in enrollments]

        # Get the user's pace from CourseUser
        from app.models import CourseUser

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
        """Return TestInfo list for a participant.

        Test results are aggregated by test number across all historical non-Demo
        enrollments (R2): the best result (passed > failed) is used for status.
        """
        now = datetime.now(tz=BERLIN_TZ)

        # Use active non-Demo enrollments for schedule/available dates
        active_enrollments = self._get_user_active_nondemo_enrollments(user_id)
        runs = [e.course_run for e in active_enrollments]
        enrolled_run_ids = [r.id for r in runs]

        from app.models import CourseUser

        cu = (
            self.db.query(CourseUser)
            .filter(CourseUser.user_id == user_id, CourseUser.course_id == self.course.id)
            .first()
        )
        pace = cu.pace if cu else "normal"
        unit_schedule = self._build_schedule(pace, runs)

        # Cross-run aggregated results by test number
        aggregated_results = self._aggregate_test_results_for_user(user_id)

        # Build all registrations (for showing current registration info)
        registrations = (
            self.db.query(TestRegistration)
            .filter(TestRegistration.user_id == user_id)
            .join(TestRegistration.test)
            .filter(Test.course_id == self.course.id)
            .all()
        )

        # Group all registrations by test_id
        all_regs_by_test: dict[int, list[TestRegistration]] = {}
        for reg in registrations:
            all_regs_by_test.setdefault(reg.test_id, []).append(reg)

        # Per test: pick the most recent registration for display, but use
        # cross-run aggregated result for status.
        reg_by_test: dict[int, TestRegistration] = {}
        result_by_test: dict[int, TestResult | None] = {}
        for test_id, regs in all_regs_by_test.items():
            sorted_regs = sorted(regs, key=lambda r: r.registered_at, reverse=True)
            reg_by_test[test_id] = sorted_regs[0]

            # Find the best result across all registrations for this test
            best_result: TestResult | None = None
            for r in sorted_regs:
                if r.result and r.result.passed is True:
                    best_result = r.result
                    break  # Passed is best, no need to look further
            else:
                # Check for failed result
                for r in sorted_regs:
                    if r.result and r.result.passed is False:
                        best_result = r.result
                        break

            result_by_test[test_id] = best_result

        # Available test dates per test (for enrolled runs)
        all_test_dates: dict[int, list[TestDate]] = {}
        if enrolled_run_ids and self.course.tests:
            for t in self.course.tests:
                dates = (
                    self.db.query(TestDate)
                    .filter(
                        TestDate.course_run_id.in_(enrolled_run_ids),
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

            # Use cross-run aggregated result for status calculation
            agg_value = aggregated_results.get(test.running_number)
            # Build a synthetic TestResult-like value from aggregation
            aggregated_result = result_by_test.get(test.id)

            if agg_value is True:
                # Cross-run: passed somewhere – determine on-time vs late
                if due_date and registration and registration.test_date.scheduled_at > due_date:
                    status = TestStatus.PASSED_LATE
                else:
                    status = TestStatus.PASSED_ON_TIME
            elif agg_value is False:
                status = TestStatus.FAILED
            elif aggregated_result is not None:
                # Fallback to per-registration logic for edge cases
                test_result = aggregated_result
                if test_result.passed is True:
                    if due_date and registration and registration.test_date.scheduled_at > due_date:
                        status = TestStatus.PASSED_LATE
                    else:
                        status = TestStatus.PASSED_ON_TIME
                elif test_result.passed is False:
                    status = TestStatus.FAILED
                else:
                    status = self._calculate_test_status(test, due_date, registration, aggregated_result, now)
            else:
                status = self._calculate_test_status(test, due_date, registration, None, now)

            available = all_test_dates.get(test.id, [])
            result.append(
                TestInfo(
                    test=test,
                    status=status,
                    due_date=due_date,
                    registration=registration,
                    result=aggregated_result,
                    available_dates=available,
                )
            )

        return result

    def _build_participant_info(
        self, user: User, pace: str, course_runs_count: int = 1
    ) -> ParticipantInfo:
        unit_infos = self.get_unit_progress_for_user(user.id)
        test_infos = self.get_test_progress_for_user(user.id)

        overdue_units = sum(
            1
            for ui in unit_infos
            if ui.status in (UnitStatus.NOT_STARTED, UnitStatus.BEHIND)
        )
        overdue_tests = sum(
            1 for ti in test_infos if ti.status == TestStatus.OVERDUE
        )
        completed_units = sum(
            1
            for ui in unit_infos
            if ui.status in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE)
        )

        # Use cross-run aggregated results for passed/failed counts
        aggregated = self._aggregate_test_results_for_user(user.id)
        passed_tests = sum(1 for v in aggregated.values() if v is True)
        failed_tests = sum(1 for v in aggregated.values() if v is False)

        next_unit = next(
            (
                ui.unit.title
                for ui in unit_infos
                if ui.status not in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE)
            ),
            "—",
        )
        next_test = next(
            (
                ti.test.title
                for ti in test_infos
                if ti.status not in (TestStatus.PASSED_ON_TIME, TestStatus.PASSED_LATE)
            ),
            "—",
        )

        if overdue_units >= 4 or overdue_tests >= 2:
            status = ParticipantStatus.RED
        elif overdue_units >= 2 or overdue_tests >= 1:
            status = ParticipantStatus.YELLOW
        else:
            status = ParticipantStatus.GREEN

        return ParticipantInfo(
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            pace=pace,
            overdue_units=overdue_units,
            overdue_tests=overdue_tests,
            status=status,
            completed_units=completed_units,
            total_units=len(unit_infos),
            passed_tests=passed_tests,
            total_tests=len(test_infos),
            failed_tests=failed_tests,
            next_unit=next_unit,
            next_test=next_test,
            course_runs_count=course_runs_count,
        )

    def get_participant_overview(self) -> list[ParticipantInfo]:
        """Return overview of all participants for instructor dashboard.

        Excludes staff-role users (R6). Uses cross-run aggregation for test counts (R2).
        """
        from app.models import CourseUser

        course_users = (
            self.db.query(CourseUser)
            .join(CourseUser.user)
            .filter(
                CourseUser.course_id == self.course.id,
                CourseUser.is_participant == True,   # noqa: E712
                User.is_staff == False,              # noqa: E712 exclude staff
            )
            .all()
        )

        participants = []
        for cu in course_users:
            course_runs_count = len(self._get_user_active_nondemo_enrollments(cu.user.id))
            participants.append(
                self._build_participant_info(cu.user, cu.pace, course_runs_count)
            )
        return participants

    def get_run_participant_overview(self, course_run: CourseRun) -> list[ParticipantInfo]:
        """Return an overview scoped to the participants enrolled in one run.

        Filters out staff-role users and Demo-run enrollments (R6).
        Test counts use cross-run aggregation across all historical non-Demo
        enrollments (R2). Each participant's Course runs count reflects their
        active non-Demo enrollment total (R5).
        """
        from app.models import CourseUser

        # Active non-Demo enrollments in this specific run, excluding staff
        enrollments = (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.user)
            .filter(
                CourseRunEnrollment.course_run_id == course_run.id,
                CourseRunEnrollment.is_active.isnot(False),  # noqa: E712 active or legacy
                User.is_staff == False,                  # noqa: E712 exclude staff
            )
            .order_by(CourseRunEnrollment.enrolled_at)
            .all()
        )

        participants = []
        for enrollment in enrollments:
            user = enrollment.user
            cu = (
                self.db.query(CourseUser)
                .filter(
                    CourseUser.user_id == user.id,
                    CourseUser.course_id == self.course.id,
                )
                .first()
            )
            pace = cu.pace if cu else "normal"

            # Count of active non-Demo course runs for this user
            course_runs_count = len(self._get_user_active_nondemo_enrollments(user.id))

            participants.append(
                self._build_participant_info(user, pace, course_runs_count)
            )

        return participants
