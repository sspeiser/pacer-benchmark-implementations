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
            "pending_grade": "status-registered",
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


@dataclass
class RunParticipantInfo:
    """Participant info scoped to a single course run."""
    user_id: int
    username: str
    email: str
    full_name: str
    completed_units: int
    total_units: int
    passed_tests: int
    total_tests: int
    failed_tests: int  # total failed sittings (across whole history)
    open_failures: int | None  # failed sittings of next test; None if no next test
    days_since_last_attended: int | None  # whole days since last attended test; None if never
    has_future_registration: bool  # has any registration for a future date
    status: ParticipantStatus
    course_runs_count: int = 0


@dataclass
class NextTestSummaryRow:
    """One row in the next-test summary table."""
    test_id: int
    test_number: int
    test_title: str
    up_next: int  # how many participants have this test as their next test
    second_or_later: int  # of those, how many have at least one failed sitting of it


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
            if result.attended:
                # Student attended the test
                if result.passed is True:
                    # Passed
                    if due_date and registration and registration.test_date.scheduled_at > due_date:
                        return TestStatus.PASSED_LATE
                    return TestStatus.PASSED_ON_TIME
                elif result.passed is False:
                    # Attended AND explicitly graded as fail = FAILED
                    return TestStatus.FAILED
                else:
                    # Attended but no pass/fail recorded = PENDING_GRADE
                    return TestStatus.PENDING_GRADE
            else:
                # Absent — treat as "not taken": overdue if past due date, otherwise not yet due
                if due_date is None or now < due_date:
                    return TestStatus.NOT_YET_DUE
                return TestStatus.OVERDUE

        # No result recorded at all
        if registration:
            return TestStatus.PENDING_GRADE
        if due_date is None or now < due_date:
            return TestStatus.NOT_YET_DUE
        return TestStatus.OVERDUE

    def _get_demo_run_ids(self) -> set[int]:
        """Return the set of course run ids that are demo runs for this course."""
        demo_runs = (
            self.db.query(CourseRun.id)
            .filter(
                CourseRun.course_id == self.course.id,
                CourseRun.status == "demo",
            )
            .all()
        )
        return {r.id for r in demo_runs}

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

    def get_test_progress_for_user(
        self, user_id: int, exclude_demo_runs: bool = False
    ) -> list[TestInfo]:
        """Return TestInfo list for a participant.

        Aggregates test results by test across all runs the user is enrolled in.
        For each test, uses the best result (any pass counts as passed).

        When exclude_demo_runs=True, registrations belonging to demo course runs
        are excluded from the aggregation.
        """
        now = datetime.now(tz=BERLIN_TZ)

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
        enrolled_run_ids = [r.id for r in runs]

        from app.models import CourseUser

        cu = (
            self.db.query(CourseUser)
            .filter(CourseUser.user_id == user_id, CourseUser.course_id == self.course.id)
            .first()
        )
        pace = cu.pace if cu else "normal"
        unit_schedule = self._build_schedule(pace, runs)

        # Build test registrations and results
        registrations = (
            self.db.query(TestRegistration)
            .filter(TestRegistration.user_id == user_id)
            .join(TestRegistration.test)
            .filter(Test.course_id == self.course.id)
            .all()
        )

        # If excluding demo runs, filter out registrations whose test_date
        # belongs to a demo run
        if exclude_demo_runs:
            demo_run_ids = self._get_demo_run_ids()
            if demo_run_ids:
                registrations = [
                    r for r in registrations
                    if r.test_date_id not in (
                        td.id for td in self.db.query(TestDate)
                        .filter(TestDate.course_run_id.in_(demo_run_ids))
                        .all()
                    )
                ]

        # Group all registrations by test_id and determine best outcome
        reg_by_test: dict[int, list[TestRegistration]] = {}
        for reg in registrations:
            reg_by_test.setdefault(reg.test_id, []).append(reg)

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

            # Determine best outcome across all registrations for this test
            regs_for_test = reg_by_test.get(test.id, [])
            best_registration: TestRegistration | None = None
            best_result: TestResult | None = None

            for reg in regs_for_test:
                if reg.result:
                    if reg.result.passed is True:
                        # Only count as passed when the student attended
                        if reg.result.attended:
                            best_registration = reg
                            best_result = reg.result
                            break  # Pass is the best possible outcome
                    elif reg.result.passed is False and reg.result.attended:
                        # Only count as failed when attended AND explicitly graded as fail
                        if best_result is None:
                            best_registration = reg
                            best_result = reg.result

            # If no resolution found yet, fall back to any registration with a result
            if best_result is None:
                for reg in regs_for_test:
                    if reg.result:
                        best_registration = reg
                        best_result = reg.result
                        break

            # Ungraded registration — use it as fallback
            if best_registration is None:
                for reg in regs_for_test:
                    best_registration = reg
                    break

            # If no registration at all, status depends on due date
            status = self._calculate_test_status(
                test, due_date, best_registration, best_result, now
            )

            available = all_test_dates.get(test.id, [])
            result.append(
                TestInfo(
                    test=test,
                    status=status,
                    due_date=due_date,
                    registration=best_registration,
                    result=best_result,
                    available_dates=available,
                )
            )

        return result

    def _count_non_demo_enrollments(self, user_id: int) -> int:
        """Count non-demo course run enrollments for a user in this course."""
        demo_run_ids = self._get_demo_run_ids()
        query = (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user_id,
                CourseRun.course_id == self.course.id,
            )
        )
        if demo_run_ids:
            query = query.filter(~CourseRun.id.in_(demo_run_ids))
        return query.count()

    def _count_total_failed_sittings(self, user_id: int) -> int:
        """Count ALL failed sittings for a user across all course tests and runs.

        A 'failed sitting' is a TestResult where attended=True AND passed=False.
        Failing the same test multiple times counts each time.
        """
        # Get all course test IDs
        test_ids = [t.id for t in self.course.tests]
        if not test_ids:
            return 0

        return (
            self.db.query(TestResult)
            .join(TestRegistration, TestRegistration.id == TestResult.test_registration_id)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id.in_(test_ids),
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == False,  # noqa: E712
            )
            .count()
        )

    def _find_next_test_id(self, user_id: int) -> int | None:
        """Return the id of the lowest-numbered test with no passing result.

        A passing result = attended=True AND passed=True.
        Returns None if all tests have been passed.
        """
        for test in self.course.tests:
            has_passing = (
                self.db.query(TestRegistration)
                .join(TestResult, TestResult.test_registration_id == TestRegistration.id)
                .filter(
                    TestRegistration.user_id == user_id,
                    TestRegistration.test_id == test.id,
                    TestResult.attended == True,  # noqa: E712
                    TestResult.passed == True,  # noqa: E712
                )
                .count()
                > 0
            )
            if not has_passing:
                return test.id
        return None

    def _count_open_failures(self, user_id: int, next_test_id: int) -> int:
        """Count failed sittings of the user's next test."""
        return (
            self.db.query(TestResult)
            .join(TestRegistration, TestRegistration.id == TestResult.test_registration_id)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == next_test_id,
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == False,  # noqa: E712
            )
            .count()
        )

    def _days_since_last_attended(self, user_id: int) -> int | None:
        """Return whole days since the most recent attended test.

        Returns None if the user has never attended a test.
        Only counts registrations where a result exists with attended=True.
        """
        now = datetime.now(tz=BERLIN_TZ)
        today = now.date()

        # Find all course test IDs
        test_ids = [t.id for t in self.course.tests]
        if not test_ids:
            return None

        # Find the most recent attended test date
        latest = (
            self.db.query(TestDate.scheduled_at)
            .join(TestRegistration, TestRegistration.test_date_id == TestDate.id)
            .join(TestResult, TestResult.test_registration_id == TestRegistration.id)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id.in_(test_ids),
                TestResult.attended == True,  # noqa: E712
            )
            .order_by(TestDate.scheduled_at.desc())
            .first()
        )

        if latest is None:
            return None

        last_date = latest[0].date()
        delta = today - last_date
        return delta.days

    def _has_future_registration(self, user_id: int) -> bool:
        """Check if the user has any test registration for a future date.

        A registration counts if its test_date.scheduled_at is in the future.
        Only considers registrations for tests belonging to this course.
        """
        now = datetime.now(tz=BERLIN_TZ)
        test_ids = [t.id for t in self.course.tests]
        if not test_ids:
            return False

        count = (
            self.db.query(TestDate)
            .join(TestRegistration, TestRegistration.test_date_id == TestDate.id)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id.in_(test_ids),
                TestDate.scheduled_at > now,
            )
            .count()
        )
        return count > 0

    def _has_failed_sittings_of_test(self, user_id: int, test_id: int) -> bool:
        """Check if a user has at least one failed sitting of a specific test."""
        return (
            self.db.query(TestResult)
            .join(TestRegistration, TestRegistration.id == TestResult.test_registration_id)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == test_id,
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == False,  # noqa: E712
            )
            .count()
            > 0
        )

    def get_participant_overview(self) -> list[ParticipantInfo]:
        """Return overview of all participants for instructor dashboard."""
        from app.models import CourseUser

        course_users = (
            self.db.query(CourseUser)
            .filter(CourseUser.course_id == self.course.id, CourseUser.is_participant == True)  # noqa: E712
            .all()
        )

        participants = []
        for cu in course_users:
            user = cu.user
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
            passed_tests = sum(
                1
                for ti in test_infos
                if ti.status in (TestStatus.PASSED_ON_TIME, TestStatus.PASSED_LATE)
            )

            if overdue_units >= 4 or overdue_tests >= 2:
                status = ParticipantStatus.RED
            elif overdue_units >= 2 or overdue_tests >= 1:
                status = ParticipantStatus.YELLOW
            else:
                status = ParticipantStatus.GREEN

            participants.append(
                ParticipantInfo(
                    user_id=user.id,
                    email=user.email,
                    full_name=user.full_name,
                    pace=cu.pace,
                    overdue_units=overdue_units,
                    overdue_tests=overdue_tests,
                    status=status,
                    completed_units=completed_units,
                    total_units=len(unit_infos),
                    passed_tests=passed_tests,
                    total_tests=len(test_infos),
                )
            )

        return participants

    def get_run_participant_overview(
        self, course_run: CourseRun
    ) -> list[RunParticipantInfo]:
        """Return overview of participants enrolled in a specific course run."""

        # Get enrollments for this run
        enrollments = (
            self.db.query(CourseRunEnrollment)
            .filter(CourseRunEnrollment.course_run_id == course_run.id)
            .all()
        )

        participants: list[RunParticipantInfo] = []
        for enrollment in enrollments:
            user = enrollment.user

            # Exclude staff-role users from progression figures
            if user.is_staff:
                continue

            # Build schedule using this specific run only
            unit_infos = self.get_unit_progress_for_user(user.id)
            test_infos = self.get_test_progress_for_user(user.id, exclude_demo_runs=True)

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

            # Total failed sittings across whole history (not just this run)
            total_failed_sittings = self._count_total_failed_sittings(user.id)

            # Find the next test (first with no passing result)
            next_test_id = self._find_next_test_id(user.id)

            # Open failures: failed sittings of the next test
            open_failures: int | None = None
            if next_test_id is not None:
                open_failures = self._count_open_failures(user.id, next_test_id)

            # Days since last attended test
            days_since_last_attended = self._days_since_last_attended(user.id)

            # Has any future registration
            has_future_reg = self._has_future_registration(user.id)

            # Determine participant status
            if overdue_units >= 4 or overdue_tests >= 2:
                status = ParticipantStatus.RED
            elif overdue_units >= 2 or overdue_tests >= 1:
                status = ParticipantStatus.YELLOW
            else:
                status = ParticipantStatus.GREEN

            # Count of non-demo course runs this user is enrolled in
            course_runs_count = self._count_non_demo_enrollments(user.id)

            participants.append(
                RunParticipantInfo(
                    user_id=user.id,
                    username=user.username,
                    email=user.email,
                    full_name=user.full_name,
                    completed_units=completed_units,
                    total_units=len(unit_infos),
                    passed_tests=passed_tests,
                    total_tests=len(test_infos),
                    failed_tests=total_failed_sittings,
                    open_failures=open_failures,
                    days_since_last_attended=days_since_last_attended,
                    has_future_registration=has_future_reg,
                    status=status,
                    course_runs_count=course_runs_count,
                )
            )

        return participants

    def get_run_next_test_summary(
        self, course_run: CourseRun
    ) -> list[NextTestSummaryRow]:
        """Build the next-test summary for a course run.

        For each test of the course, count how many of this run's participants
        have that test as their next test (up_next), and of those, how many
        have at least one failed sitting of it (second_or_later).
        """
        # Get enrolled user ids for this run (excluding staff)
        enrollments = (
            self.db.query(CourseRunEnrollment)
            .filter(CourseRunEnrollment.course_run_id == course_run.id)
            .all()
        )

        # Map: test_id -> {"up_next": count, "second_or_later": count}
        summary_map: dict[int, dict[str, int]] = {}
        for test in self.course.tests:
            summary_map[test.id] = {"up_next": 0, "second_or_later": 0}

        for enrollment in enrollments:
            user = enrollment.user
            if user.is_staff:
                continue

            next_test_id = self._find_next_test_id(user.id)
            if next_test_id is not None and next_test_id in summary_map:
                summary_map[next_test_id]["up_next"] += 1
                if self._has_failed_sittings_of_test(user.id, next_test_id):
                    summary_map[next_test_id]["second_or_later"] += 1

        # Build rows ordered by test running_number (self.course.tests is already ordered)
        rows: list[NextTestSummaryRow] = []
        for test in self.course.tests:
            data = summary_map[test.id]
            rows.append(
                NextTestSummaryRow(
                    test_id=test.id,
                    test_number=test.running_number,
                    test_title=test.title,
                    up_next=data["up_next"],
                    second_or_later=data["second_or_later"],
                )
            )

        return rows
