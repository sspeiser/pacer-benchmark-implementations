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
    CourseUser,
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
    PENDING_GRADE = "pending_grade"
    PASSED_ON_TIME = "passed_on_time"
    PASSED_LATE = "passed_late"
    FAILED = "failed"

    @property
    def css_class(self) -> str:
        return {
            "not_yet_due": "status-grey",
            "overdue": "status-red",
            "pending_grade": "status-pending",
            "passed_on_time": "status-passed",
            "passed_late": "status-passed",
            "failed": "status-failed",
        }[self.value]

    @property
    def label(self) -> str:
        return {
            "not_yet_due": "Not yet due",
            "overdue": "Overdue",
            "pending_grade": "Pending grade",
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
    course_run_count: int = 1
    # New per-student metrics (run overview)
    total_test_failures: int = 0
    open_failures: int | None = None
    days_since_last_attended: int | None = None
    registered_ahead: bool = False
    next_test_number: int | None = None


@dataclass
class NextTestSummaryRow:
    """One row for the next-test summary table."""
    test_number: int
    test_title: str
    up_next: int = 0
    second_or_later_try: int = 0


class ProgressCalculator:
    def __init__(self, db: Session, course: Course) -> None:
        self.db = db
        self.course = course

    def _get_all_user_test_results_by_number(
        self, user_id: int
    ) -> dict[int, TestResult]:
        """Return best TestResult per test running_number across ALL runs.

        Priority: pass > attended-fail > not-attended (absent).
        Among results of equal priority, the most recently recorded is kept.
        """
        regs = (
            self.db.query(TestRegistration)
            .join(TestRegistration.test_date)
            .join(TestDate.course_run)
            .filter(
                TestRegistration.user_id == user_id,
                CourseRun.course_id == self.course.id,
            )
            .all()
        )

        def _priority(r: TestResult) -> int:
            """Higher is better. Pass > attended-fail > absent."""
            if r.passed is True:
                return 3
            if r.attended and r.passed is False:
                return 2
            # Absent or no pass/fail decision
            return 1

        # Group by test running_number
        best: dict[int, TestResult] = {}
        for reg in regs:
            if not reg.result:
                continue
            rn = reg.test.running_number
            existing = best.get(rn)
            if existing is None:
                best[rn] = reg.result
            else:
                new_pri = _priority(reg.result)
                old_pri = _priority(existing)
                if new_pri > old_pri:
                    best[rn] = reg.result
                elif new_pri == old_pri and reg.result.recorded_at > existing.recorded_at:
                    # Same priority, keep latest
                    best[rn] = reg.result

        return best

    def _get_latest_registration_by_number(
        self, user_id: int
    ) -> dict[int, TestRegistration]:
        """Return most recent TestRegistration per test running_number."""
        regs = (
            self.db.query(TestRegistration)
            .join(TestRegistration.test_date)
            .join(TestDate.course_run)
            .filter(
                TestRegistration.user_id == user_id,
                CourseRun.course_id == self.course.id,
            )
            .all()
        )

        latest: dict[int, TestRegistration] = {}
        for reg in regs:
            rn = reg.test.running_number
            if rn not in latest or reg.registered_at > latest[rn].registered_at:
                latest[rn] = reg

        return latest

    def _get_user_enrollments(self, user_id: int) -> list[CourseRunEnrollment]:
        """Get all current enrollments for a user in this course."""
        return (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user_id,
                CourseRun.course_id == self.course.id,
            )
            .order_by(CourseRunEnrollment.sequence)
            .all()
        )

    def _get_user_enrolled_runs(self, user_id: int) -> list[CourseRun]:
        """Get all runs a user is currently enrolled in."""
        return [e.course_run for e in self._get_user_enrollments(user_id)]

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
        # If a result record exists, check attendance first
        if result:
            # Not attended (or absent) — treat as test not taken.
            # Attendance is authoritative: an absence can never be a failure.
            if not result.attended:
                if due_date is None or now < due_date:
                    return TestStatus.NOT_YET_DUE
                return TestStatus.OVERDUE

            # Attended — check for pass/fail decision
            if result.passed is True:
                if due_date and registration and registration.test_date.scheduled_at > due_date:
                    return TestStatus.PASSED_LATE
                return TestStatus.PASSED_ON_TIME
            if result.passed is False:
                return TestStatus.FAILED

            # Attended but no pass/fail recorded → pending grade
            return TestStatus.PENDING_GRADE

        # No result record but registered → awaiting a grade (never overdue)
        if registration:
            return TestStatus.PENDING_GRADE

        # Never registered: depends on due date
        if due_date is None or now < due_date:
            return TestStatus.NOT_YET_DUE
        return TestStatus.OVERDUE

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
        """Return TestInfo list for a participant, aggregating results across all runs."""
        now = datetime.now(tz=BERLIN_TZ)

        enrollments = self._get_user_enrollments(user_id)
        runs = [e.course_run for e in enrollments]
        enrolled_run_ids = [r.id for r in runs]

        cu = (
            self.db.query(CourseUser)
            .filter(CourseUser.user_id == user_id, CourseUser.course_id == self.course.id)
            .first()
        )
        pace = cu.pace if cu else "normal"
        unit_schedule = self._build_schedule(pace, runs)

        # Cross-run: aggregate results by test running_number
        best_results = self._get_all_user_test_results_by_number(user_id)
        latest_regs = self._get_latest_registration_by_number(user_id)

        # Build per-test list keyed by running_number
        test_by_number: dict[int, Test] = {}
        for t in self.course.tests:
            test_by_number[t.running_number] = t

        # Available test dates per test (for enrolled runs only)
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
            rn = test.running_number
            due_date = unit_schedule.get(test.after_unit_id) if test.after_unit_id else None

            # Use latest registration for display (registration date, etc.)
            registration = latest_regs.get(rn)
            # Use best result cross-run for status
            test_result = best_results.get(rn)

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
    ) -> ParticipantInfo:
        """Compute participant progress info given a set of runs to base the schedule on."""
        user = (
            self.db.query(User)
            .filter(User.id == user_id)
            .first()
        )
        assert user is not None

        unit_infos = self._get_unit_progress_for_user_and_runs(user_id, runs, pace)
        test_infos = self._get_test_progress_for_user_and_runs(user_id, runs, pace)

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
        passed_tests = sum(
            1
            for ti in test_infos
            if ti.status in (TestStatus.PASSED_ON_TIME, TestStatus.PASSED_LATE)
        )
        failed_tests = sum(
            1 for ti in test_infos if ti.status == TestStatus.FAILED
        )

        # Next unit: first non-completed unit
        next_unit: str | None = None
        for ui in unit_infos:
            if ui.status not in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE):
                next_unit = ui.unit.title
                break

        # Next test: first test without a passing result
        next_test: str | None = None
        next_test_number: int | None = None
        for ti in test_infos:
            if ti.status not in (TestStatus.PASSED_ON_TIME, TestStatus.PASSED_LATE):
                next_test = ti.test.title
                next_test_number = ti.test.running_number
                break

        # --- New per-student metrics ---

        # Total failed sittings across all tests and runs
        total_test_failures = self._count_total_failed_sittings(user_id)

        # Open failures: failed sittings of the next test (need to find by running_number)
        if next_test_number is not None:
            # Find the test object for this running_number
            next_test_obj = next(
                (t for t in self.course.tests if t.running_number == next_test_number),
                None,
            )
            if next_test_obj is not None:
                open_failures: int | None = self._count_failed_sittings_of_test(
                    user_id, next_test_obj.id
                )
            else:
                open_failures = None
        else:
            open_failures = None

        # Days since last attended test
        days_since_last_attended = self._days_since_last_attended(user_id)

        # Whether any registration is for a future date
        registered_ahead = self._has_future_registration(user_id)

        if overdue_units >= 4 or overdue_tests >= 2:
            status = ParticipantStatus.RED
        elif overdue_units >= 2 or overdue_tests >= 1:
            status = ParticipantStatus.YELLOW
        else:
            status = ParticipantStatus.GREEN

        # Count how many runs this user is enrolled in (for this course)
        course_run_count = len(self._get_user_enrollments(user_id))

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
            course_run_count=course_run_count,
            total_test_failures=total_test_failures,
            open_failures=open_failures,
            days_since_last_attended=days_since_last_attended,
            registered_ahead=registered_ahead,
            next_test_number=next_test_number,
        )

    def _count_total_failed_sittings(self, user_id: int) -> int:
        """Count all failed sittings across all tests and runs for a user.

        A failed sitting is a registration where the student attended and was
        graded as failing (attended=True, passed=False). Failing the same test
        twice counts as two.
        """
        results = (
            self.db.query(TestResult)
            .join(TestRegistration, TestRegistration.id == TestResult.test_registration_id)
            .join(TestRegistration.test)
            .filter(
                TestRegistration.user_id == user_id,
                Test.course_id == self.course.id,
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == False,  # noqa: E712
            )
            .all()
        )
        return len(results)

    def _count_failed_sittings_of_test(
        self, user_id: int, test_id: int
    ) -> int:
        """Count failed sittings of a specific test for a user."""
        results = (
            self.db.query(TestResult)
            .join(TestRegistration, TestRegistration.id == TestResult.test_registration_id)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == test_id,
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == False,  # noqa: E712
            )
            .all()
        )
        return len(results)

    def _days_since_last_attended(self, user_id: int) -> int | None:
        """Return whole days since the most recent attended test, or None."""
        now = datetime.now(tz=BERLIN_TZ)

        latest_dt: datetime | None = None
        results = (
            self.db.query(TestResult)
            .join(TestRegistration, TestRegistration.id == TestResult.test_registration_id)
            .join(TestRegistration.test_date)
            .join(TestRegistration.test)
            .filter(
                TestRegistration.user_id == user_id,
                Test.course_id == self.course.id,
                TestResult.attended == True,  # noqa: E712
            )
            .all()
        )
        for result in results:
            reg = result.test_registration
            scheduled = reg.test_date.scheduled_at
            if scheduled.tzinfo is None:
                scheduled = scheduled.replace(tzinfo=BERLIN_TZ)
            if latest_dt is None or scheduled > latest_dt:
                latest_dt = scheduled

        if latest_dt is None:
            return None
        delta = now - latest_dt
        return delta.days

    def _has_future_registration(self, user_id: int) -> bool:
        """Check if the user has any registration for a future test date."""
        now = datetime.now(tz=BERLIN_TZ)

        regs = (
            self.db.query(TestRegistration)
            .join(TestRegistration.test_date)
            .join(TestRegistration.test)
            .filter(
                TestRegistration.user_id == user_id,
                Test.course_id == self.course.id,
            )
            .all()
        )
        for reg in regs:
            sched = reg.test_date.scheduled_at
            if sched.tzinfo is None:
                sched = sched.replace(tzinfo=BERLIN_TZ)
            if sched > now:
                return True
        return False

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
        """Return TestInfo list for a participant, scoped to specific runs.

        Uses cross-run result aggregation (across ALL runs ever enrolled in)
        for pass/fail status, but uses the provided runs for schedule and
        available test dates.
        """
        now = datetime.now(tz=BERLIN_TZ)

        enrolled_run_ids = [r.id for r in runs]
        unit_schedule = self._build_schedule(pace, runs)

        # Cross-run: aggregate results by running_number across ALL enrollments
        best_results = self._get_all_user_test_results_by_number(user_id)
        latest_regs = self._get_latest_registration_by_number(user_id)

        # Available test dates per test (for the provided runs only)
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
            rn = test.running_number
            due_date = unit_schedule.get(test.after_unit_id) if test.after_unit_id else None

            registration = latest_regs.get(rn)
            test_result = best_results.get(rn)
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

    def get_participant_overview(self) -> list[ParticipantInfo]:
        """Return overview of all participants for instructor dashboard.

        Excludes staff-role users from the list (requirement R6).
        """
        course_users = (
            self.db.query(CourseUser)
            .filter(
                CourseUser.course_id == self.course.id,
                CourseUser.is_participant == True,  # noqa: E712
            )
            .join(User, User.id == CourseUser.user_id)
            .filter(User.is_staff == False)  # noqa: E712
            .all()
        )

        participants = []
        for cu in course_users:
            enrollments = self._get_user_enrollments(cu.user_id)
            runs = [e.course_run for e in enrollments]

            participants.append(
                self._compute_participant_info(cu.user_id, cu.pace, runs)
            )

        return participants

    def get_next_not_yet_passed_test(
        self, user_id: int
    ) -> Test | None:
        """Return the lowest-numbered test with no passing result for user.

        A passing result is one where the participant attended and was graded
        as having passed (result.passed is True). If every test has a passing
        result, returns None.
        """
        # Find the highest running_number that has a passing result
        best_passing_rn = -1

        regs = (
            self.db.query(TestRegistration)
            .join(TestRegistration.test_date)
            .join(TestDate.course_run)
            .filter(
                TestRegistration.user_id == user_id,
                CourseRun.course_id == self.course.id,
            )
            .all()
        )

        for reg in regs:
            if not reg.result:
                continue
            if reg.result.attended and reg.result.passed is True:
                rn = reg.test.running_number
                if rn > best_passing_rn:
                    best_passing_rn = rn

        # Return the first test with running_number > best_passing_rn
        for test in self.course.tests:
            if test.running_number > best_passing_rn:
                return test
        return None

    def get_participant_overview_for_run(
        self,
        course_run: CourseRun,
    ) -> list[ParticipantInfo]:
        """Return overview of participants enrolled in a specific course run.

        Excludes staff-role users from the list (requirement R6).
        Uses each participant's actual enrollments for schedule computation
        (same as course-wide overview), only filtering which participants appear.
        """
        # Get non-staff enrollments for this run
        enrollment_user_ids: list[int] = [
            int(u[0]) for u in (
                self.db.query(CourseRunEnrollment.user_id)
                .filter(CourseRunEnrollment.course_run_id == course_run.id)
                .join(User, User.id == CourseRunEnrollment.user_id)
                .filter(User.is_staff == False)  # noqa: E712
                .distinct()
                .all()
            )
        ]

        participants = []
        for user_id in enrollment_user_ids:
            # Find the user's pace
            cu = (
                self.db.query(CourseUser)
                .filter(
                    CourseUser.user_id == user_id,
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
                    CourseRunEnrollment.user_id == user_id,
                    CourseRun.course_id == self.course.id,
                )
                .order_by(CourseRunEnrollment.sequence)
                .all()
            )
            runs = [e.course_run for e in all_user_enrollments]

            participants.append(
                self._compute_participant_info(user_id, pace, runs)
            )

        return participants

    def compute_next_test_summary(
        self,
        participants: list[ParticipantInfo],
    ) -> list[NextTestSummaryRow]:
        """Build the next-test summary for a run's participant list.

        For each test of the course (in order), count how many participants have
        that test as their next test and how many of those have at least one
        failed sitting of it.
        """
        rows: list[NextTestSummaryRow] = []
        for test in self.course.tests:
            row = NextTestSummaryRow(
                test_number=test.running_number,
                test_title=test.title,
            )
            # Participants whose next test is this one
            with_this_next = [
                p for p in participants
                if p.next_test_number == test.running_number
            ]
            row.up_next = len(with_this_next)
            # Of those, how many have at least one failed sitting of this test
            row.second_or_later_try = sum(
                1 for p in with_this_next
                if p.open_failures is not None and p.open_failures > 0
            )
            rows.append(row)
        return rows
