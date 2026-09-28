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
    PENDING_GRADE = "pending_grade"
    PASSED_ON_TIME = "passed_on_time"
    PASSED_LATE = "passed_late"
    FAILED = "failed"

    @property
    def css_class(self) -> str:
        return {
            "not_yet_due": "status-grey",
            "overdue": "status-red",
            "pending_grade": "status-grey",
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
    failed_tests: int = 0  # Total test failures (all failed sittings)
    next_unit: str | None = None
    next_test: str | None = None
    course_runs_count: int = 0
    username: str = ""
    open_failures: int | None = None  # Failed sittings of next test; None if no next test
    days_since_last_attended: int | None = None  # Days since last attended test; None if never attended
    has_future_registration: bool = False
    next_test_id: int | None = None  # ID of the next test (used for summary)

    @property
    def display_name(self) -> str:
        """Display name for the status badge."""
        return {
            ParticipantStatus.GREEN: "On track",
            ParticipantStatus.YELLOW: "Behind",
            ParticipantStatus.RED: "At risk",
        }[self.status]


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
        # Check if there's a result with pass/fail recorded AND attended
        if result is not None and result.attended and result.passed is not None:
            if result.passed:
                # Attended, graded as passing
                if due_date and registration and registration.test_date.scheduled_at > due_date:
                    return TestStatus.PASSED_LATE
                return TestStatus.PASSED_ON_TIME
            else:
                # Attended, graded as failing
                return TestStatus.FAILED
        
        # There's a result but either not attended or no pass/fail recorded
        if result is not None:
            # If absent (attended=False), treat as "not taken"
            if not result.attended:
                if due_date is None or now < due_date:
                    return TestStatus.NOT_YET_DUE
                return TestStatus.OVERDUE
            
            # Attended=True but no pass/fail recorded — awaiting a grade
            return TestStatus.PENDING_GRADE
        
        # No result at all — check if registered
        if registration is not None:
            # Registered but no result recorded yet — awaiting a grade
            return TestStatus.PENDING_GRADE
        
        # Never registered for this test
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
        """Return TestInfo list for a participant."""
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
        reg_by_test: dict[int, TestRegistration] = {}
        for reg in registrations:
            # Keep the most recent
            if reg.test_id not in reg_by_test or reg.registered_at > reg_by_test[reg.test_id].registered_at:
                reg_by_test[reg.test_id] = reg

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

    def _count_non_demo_runs(self, user_id: int) -> int:
        """Return the number of non-Demo runs a participant is enrolled in."""
        return (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user_id,
                CourseRun.course_id == self.course.id,
                CourseRun.status != "demo",
            )
            .count()
        )

    def _get_next_not_yet_passed_test(self, user_id: int) -> Test | None:
        """Find the lowest-numbered test for which the participant has no passing result.

        A passing result needs at least one registration with attended=True AND passed=True.
        Returns the Test if found, or None if all tests are passed (or no tests exist).
        """
        tests = (
            self.db.query(Test)
            .filter(Test.course_id == self.course.id)
            .order_by(Test.running_number)
            .all()
        )

        for test in tests:
            # Check if participant has ANY passing result for this test
            registrations = (
                self.db.query(TestRegistration)
                .filter(
                    TestRegistration.user_id == user_id,
                    TestRegistration.test_id == test.id,
                )
                .all()
            )
            has_passed = False
            for reg in registrations:
                if reg.result is not None and reg.result.attended and reg.result.passed is True:
                    has_passed = True
                    break
            if not has_passed:
                return test
        # All tests are passed (or no tests)
        return None

    def _count_total_test_failures(self, user_id: int) -> int:
        """Count total failed sittings across all registrations for the course.

        A failed sitting = attended AND graded as failing (passed=False).
        Multiple failures of the same test all count.
        """
        return (
            self.db.query(TestRegistration)
            .join(TestRegistration.test)
            .join(TestRegistration.result)
            .filter(
                TestRegistration.user_id == user_id,
                Test.course_id == self.course.id,
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == False,  # noqa: E712
            )
            .count()
        )

    def _count_open_failures(self, user_id: int, test_id: int) -> int:
        """Count failed sittings of a specific test (the next test).

        A failed sitting = attended AND graded as failing (passed=False).
        """
        return (
            self.db.query(TestRegistration)
            .join(TestRegistration.result)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == test_id,
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == False,  # noqa: E712
            )
            .count()
        )

    def _days_since_last_attended(self, user_id: int) -> int | None:
        """Return the number of whole days since the most recent attended test.

        Returns None if the participant has never attended any test.
        Only counts attended=True registrations with a recorded result.
        """
        from datetime import timedelta as td  # type: ignore[assignment]

        now = datetime.now(tz=BERLIN_TZ)

        # Find the most recent attended registration across all course tests
        latest_attended_reg = (
            self.db.query(TestRegistration)
            .join(TestRegistration.test)
            .join(TestRegistration.result)
            .join(TestRegistration.test_date)
            .filter(
                TestRegistration.user_id == user_id,
                Test.course_id == self.course.id,
                TestResult.attended == True,  # noqa: E712
            )
            .order_by(TestDate.scheduled_at.desc())
            .first()
        )

        if latest_attended_reg is None:
            return None

        last_attended_dt = latest_attended_reg.test_date.scheduled_at
        if last_attended_dt.tzinfo is None:
            last_attended_dt = last_attended_dt.replace(tzinfo=BERLIN_TZ)

        delta = now - last_attended_dt
        return delta.days

    def _has_future_registration(self, user_id: int) -> bool:
        """Check if the participant has any test registration for a future date.

        A registration is future if its scheduled_at is after now.
        """
        now = datetime.now(tz=BERLIN_TZ)

        return (
            self.db.query(TestRegistration)
            .join(TestRegistration.test_date)
            .filter(
                TestRegistration.user_id == user_id,
                TestDate.scheduled_at > now,
            )
            .count()
            > 0
        )

    @dataclass
    class _NextTestSummary:
        """Per-test summary for the next-test distribution."""
        test_number: int
        test_title: str
        up_next: int
        second_plus_try: int

    def _compute_next_test_summary(self, course_run_id: int) -> list[_NextTestSummary]:
        """Compute the next-test summary for a run.

        For each test of the course, count how many enrolled participants have it
        as their next test, and of those, how many have at least one failed sitting.
        """
        # Get enrolled user IDs for this run
        enrolled_enrollments = (
            self.db.query(CourseRunEnrollment)
            .filter(CourseRunEnrollment.course_run_id == course_run_id)
            .all()
        )
        enrolled_user_ids = {e.user_id for e in enrolled_enrollments}

        # Filter to non-staff participants only
        from app.models import CourseUser as CU
        participant_ids = (
            self.db.query(CU.user_id)
            .filter(
                CU.course_id == self.course.id,
                CU.is_participant == True,  # noqa: E712
                CU.user_id.in_(enrolled_user_ids),
            )
            .join(CU.user)
            .filter(User.is_staff == False)  # noqa: E712
            .all()
        )
        participant_ids = {row[0] for row in participant_ids}

        # For each test, compute up_next and second_plus_try counts
        tests = (
            self.db.query(Test)
            .filter(Test.course_id == self.course.id)
            .order_by(Test.running_number)
            .all()
        )

        result: list[ProgressCalculator._NextTestSummary] = []
        for test in tests:
            up_next_count = 0
            second_plus_count = 0

            for pid in participant_ids:
                next_test = self._get_next_not_yet_passed_test(pid)
                if next_test is not None and next_test.id == test.id:
                    up_next_count += 1
                    # Check if they have at least one failed sitting of this test
                    failures = (
                        self.db.query(TestRegistration)
                        .join(TestRegistration.result)
                        .filter(
                            TestRegistration.user_id == pid,
                            TestRegistration.test_id == test.id,
                            TestResult.attended == True,  # noqa: E712
                            TestResult.passed == False,  # noqa: E712
                        )
                        .count()
                    )
                    if failures > 0:
                        second_plus_count += 1

            result.append(
                ProgressCalculator._NextTestSummary(
                    test_number=test.running_number,
                    test_title=test.title,
                    up_next=up_next_count,
                    second_plus_try=second_plus_count,
                )
            )
        return result

    def get_run_participant_overview(self, course_run_id: int) -> list[ParticipantInfo]:
        """Return overview of participants enrolled in a specific run.

        Excludes staff users and only counts non-Demo enrollments for the
        course-runs column. Progress is aggregated across all runs.
        """
        from app.models import CourseUser

        # Get enrollment IDs for this specific run (non-demo only)
        course_run = (
            self.db.query(CourseRun)
            .filter(CourseRun.id == course_run_id, CourseRun.course_id == self.course.id)
            .first()
        )
        if not course_run:
            return []

        enrolled_enrollments = (
            self.db.query(CourseRunEnrollment)
            .filter(CourseRunEnrollment.course_run_id == course_run_id)
            .all()
        )
        enrolled_user_ids = {e.user_id for e in enrolled_enrollments}

        # Get participant course_users for those enrolled users, excluding staff
        course_users = (
            self.db.query(CourseUser)
            .join(CourseUser.user)
            .filter(
                CourseUser.course_id == self.course.id,
                CourseUser.is_participant == True,  # noqa: E712
                CourseUser.user_id.in_(enrolled_user_ids),
                User.is_staff == False,  # noqa: E712
            )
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

            # Total test failures: count all failed sittings across the course
            total_test_failures = self._count_total_test_failures(user.id)

            # Next test: lowest-numbered test with no passing result
            next_test_obj = self._get_next_not_yet_passed_test(user.id)
            next_test_id = next_test_obj.id if next_test_obj else None

            # Open failures: failed sittings of the next test
            if next_test_id is not None:
                open_failures_count = self._count_open_failures(user.id, next_test_id)
            else:
                # No next test (all passed) — represent as None
                open_failures_count = None

            # Days since last attended test
            days_since_last = self._days_since_last_attended(user.id)

            # Has future registration
            has_future = self._has_future_registration(user.id)

            if overdue_units >= 4 or overdue_tests >= 2:
                status = ParticipantStatus.RED
            elif overdue_units >= 2 or overdue_tests >= 1:
                status = ParticipantStatus.YELLOW
            else:
                status = ParticipantStatus.GREEN

            participants.append(
                ParticipantInfo(
                    user_id=user.id,
                    username=user.username,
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
                    failed_tests=total_test_failures,  # Total test failures
                    next_unit=None,  # No longer displayed
                    next_test=None,  # No longer displayed (but computed internally)
                    course_runs_count=self._count_non_demo_runs(user.id),
                    open_failures=open_failures_count,
                    days_since_last_attended=days_since_last,
                    has_future_registration=has_future,
                    next_test_id=next_test_id,
                )
            )

        return participants
