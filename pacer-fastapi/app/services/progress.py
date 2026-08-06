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
    course_run_count: int = 0
    # New fields for richer run overview
    total_test_failures: int = 0
    open_failures: int | None = None  # None means no next test (passed everything)
    days_since_last_attended: int | None = None  # None means never attended
    registered_ahead: bool = False


@dataclass
class NextTestSummary:
    """Summary row for one test in the next-test summary table."""
    test_number: int
    test_title: str
    up_next_count: int
    second_plus_try_count: int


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
        # Attendance is authoritative. Only a test the student actually attended
        # can be reported as passed or failed; anything else is read as "not
        # taken yet" and resolves by its due date alone.
        if result and result.attended:
            if result.passed is True:
                if due_date and registration and registration.test_date.scheduled_at > due_date:
                    return TestStatus.PASSED_LATE
                return TestStatus.PASSED_ON_TIME
            if result.passed is False:
                return TestStatus.FAILED
            # Attended, but no pass/fail decision recorded yet (a score alone is
            # not a decision): awaiting a grade — never failed, never overdue.
            return TestStatus.REGISTERED_NOT_GRADED
        if result and not result.attended:
            # Recorded absent: treated exactly as a test that was not taken. Any
            # stray pass/fail stored against it is ignored per requirement 2.
            if due_date is None or now < due_date:
                return TestStatus.NOT_YET_DUE
            return TestStatus.OVERDUE
        if registration:
            # Registered, nothing recorded yet: awaiting a grade, never overdue.
            return TestStatus.REGISTERED_NOT_GRADED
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

        # Build test registrations and results, aggregated by test number across
        # every non-demo run the user has ever been enrolled in. Results recorded
        # through a Demo run never contribute to progression figures.
        registrations = (
            self.db.query(TestRegistration)
            .filter(TestRegistration.user_id == user_id)
            .join(TestRegistration.test)
            .filter(Test.course_id == self.course.id)
            .all()
        )
        registrations = [
            reg for reg in registrations if reg.test_date.course_run.status != "demo"
        ]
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

    def _get_next_unpassed_test(self, user_id: int) -> Test | None:
        """Return the lowest-numbered test for which user has no passing result.

        A passing result requires attended=True AND passed=True on any registration
        for that test (across all course runs, excluding demo runs).
        """
        tests = (
            self.db.query(Test)
            .filter(Test.course_id == self.course.id)
            .order_by(Test.running_number)
            .all()
        )

        for test in tests:
            # Check if user has a passing result for this test
            # We check across all registrations (excluding demo runs),
            # but ANY registration with a passing result means the test is passed.
            regs = (
                self.db.query(TestRegistration)
                .join(TestRegistration.test_date)
                .filter(
                    TestRegistration.user_id == user_id,
                    TestRegistration.test_id == test.id,
                    CourseRun.status != "demo",
                )
                .all()
            )
            has_passing = False
            for reg in regs:
                if reg.result and reg.result.attended and reg.result.passed is True:
                    has_passing = True
                    break
            if not has_passing:
                return test

        return None  # All tests are passed

    def _count_total_failures(self, user_id: int) -> int:
        """Count total failed sittings across all tests in the course.

        A failed sitting is a registration where attended=True AND passed=False
        (across all course runs, excluding demo runs). Failing the same test twice
        counts as two; failing and later passing still counts the failure.
        """
        result = (
            self.db.query(TestResult)
            .join(TestResult.test_registration)
            .join(TestDate, TestRegistration.test_date_id == TestDate.id)
            .join(CourseRun, TestDate.course_run_id == CourseRun.id)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id.in_([t.id for t in self.course.tests]),
                CourseRun.status != "demo",
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == False,   # noqa: E712
            )
            .count()
        )
        return result

    def _count_failures_for_test(self, user_id: int, test_id: int) -> int:
        """Count failed sittings for a specific test.

        Same definition as _count_total_failures but scoped to one test.
        """
        result = (
            self.db.query(TestResult)
            .join(TestResult.test_registration)
            .join(TestDate, TestRegistration.test_date_id == TestDate.id)
            .join(CourseRun, TestDate.course_run_id == CourseRun.id)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == test_id,
                CourseRun.status != "demo",
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == False,   # noqa: E712
            )
            .count()
        )
        return result

    def _days_since_last_attended(self, user_id: int) -> int | None:
        """Return the number of whole days since the most recent attended test,
        or None if they have never attended a test.

        Only considers tests from non-demo runs and for this course.
        """
        from datetime import datetime as dt_now
        
        latest_attendance = (
            self.db.query(TestResult.recorded_at)
            .join(TestResult.test_registration)
            .join(TestDate, TestRegistration.test_date_id == TestDate.id)
            .join(CourseRun, TestDate.course_run_id == CourseRun.id)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id.in_([t.id for t in self.course.tests]),
                CourseRun.status != "demo",
                TestResult.attended == True,  # noqa: E712
            )
            .order_by(TestResult.recorded_at.desc())
            .first()
        )
        if not latest_attendance:
            return None
        
        recorded_at = latest_attendance.recorded_at
        now = dt_now.now(tz=BERLIN_TZ)
        if recorded_at.tzinfo is None:
            recorded_at = recorded_at.replace(tzinfo=BERLIN_TZ)
        delta = now - recorded_at
        return delta.days

    def _has_future_registration(self, user_id: int) -> bool:
        """Return True if the user has any registration for a test date in the future."""
        from datetime import datetime as dt_now
        
        now = dt_now.now(tz=BERLIN_TZ)
        has_future = (
            self.db.query(TestRegistration)
            .join(TestRegistration.test_date)
            .filter(
                TestRegistration.user_id == user_id,
                TestDate.scheduled_at > now,
            )
            .first()
        ) is not None
        return has_future

    def _has_any_failed_sitting_for_test(self, user_id: int, test_id: int) -> bool:
        """Return True if the user has at least one failed sitting for a specific test."""
        count = self._count_failures_for_test(user_id, test_id)
        return count > 0

    def _build_participant_info(self, user: User, pace: str) -> ParticipantInfo:
        unit_infos = self.get_unit_progress_for_user(user.id)
        test_infos = self.get_test_progress_for_user(user.id)

        # Number of runs the participant is enrolled in, excluding Demo runs, so
        # the count reads the same regardless of which run's overview is open.
        course_run_count = (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user.id,
                CourseRun.course_id == self.course.id,
                CourseRun.status != "demo",
            )
            .count()
        )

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
        failed_tests = sum(1 for ti in test_infos if ti.status == TestStatus.FAILED)

        next_unit = next(
            (
                ui.unit.title
                for ui in unit_infos
                if ui.status not in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE)
            ),
            "—",
        )
        # Use the dedicated helper to find the next unpassed test
        next_test_obj = self._get_next_unpassed_test(user.id)
        next_test = next_test_obj.title if next_test_obj else "—"

        # New fields for richer run overview
        total_test_failures = self._count_total_failures(user.id)
        open_failures = self._count_failures_for_test(user.id, next_test_obj.id) if next_test_obj is not None else None
        days_since_last_attended = self._days_since_last_attended(user.id)
        registered_ahead = self._has_future_registration(user.id)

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
            course_run_count=course_run_count,
            total_test_failures=total_test_failures,
            open_failures=open_failures,
            days_since_last_attended=days_since_last_attended,
            registered_ahead=registered_ahead,
        )

    def get_participant_overview(self) -> list[ParticipantInfo]:
        """Return overview of all participants for instructor dashboard."""
        from app.models import CourseUser

        course_users = (
            self.db.query(CourseUser)
            .join(CourseUser.user)
            .filter(
                CourseUser.course_id == self.course.id,
                CourseUser.is_participant == True,  # noqa: E712
                User.is_staff == False,  # noqa: E712
            )
            .all()
        )

        return [self._build_participant_info(cu.user, cu.pace) for cu in course_users]

    def get_run_participant_overview(self, course_run: CourseRun) -> list[ParticipantInfo]:
        """Return an overview scoped to the participants enrolled in one run."""
        from app.models import CourseUser

        enrollments = (
            self.db.query(CourseRunEnrollment)
            .filter(CourseRunEnrollment.course_run_id == course_run.id)
            .order_by(CourseRunEnrollment.enrolled_at)
            .all()
        )

        participants = []
        for enrollment in enrollments:
            user = enrollment.user
            # Staff-role users never appear on a run's overview.
            if user.is_staff:
                continue
            cu = (
                self.db.query(CourseUser)
                .filter(
                    CourseUser.user_id == user.id,
                    CourseUser.course_id == self.course.id,
                )
                .first()
            )
            pace = cu.pace if cu else "normal"
            participants.append(self._build_participant_info(user, pace))

        return participants

    def get_run_next_test_summary(self, course_run: CourseRun) -> list[NextTestSummary]:
        """Build the next-test summary for this run's participants.

        For each test of the course (in order), compute:
        - up_next_count: how many of this run's participants have that test as
          their next test;
        - second_plus_try_count: of those, how many have at least one failed
          sitting of that test.
        """
        from app.models import CourseUser

        enrollments = (
            self.db.query(CourseRunEnrollment)
            .filter(CourseRunEnrollment.course_run_id == course_run.id)
            .all()
        )

        # Get user IDs for non-staff participants in this run
        participant_user_ids: list[int] = []
        for enrollment in enrollments:
            if not enrollment.user.is_staff:
                participant_user_ids.append(enrollment.user.id)

        # Compute each test's "next" object and failed-sitting status per user
        user_next_test_id: dict[int, int | None] = {}
        user_has_failure_for_test: dict[int, set[int]] = {}

        for uid in participant_user_ids:
            next_test = self._get_next_unpassed_test(uid)
            if next_test is not None:
                user_next_test_id[uid] = next_test.id
            else:
                user_next_test_id[uid] = None

            # Find which tests this user has any failed sitting for
            failing_test_ids: set[int] = set()
            results = (
                self.db.query(TestResult)
                .join(TestResult.test_registration)
                .join(TestRegistration.test_date)
                .filter(
                    TestRegistration.user_id == uid,
                    CourseRun.status != "demo",
                    TestResult.attended == True,  # noqa: E712
                    TestResult.passed == False,   # noqa: E712
                )
                .all()
            )
            for r in results:
                failing_test_ids.add(r.test_registration.test_id)
            user_has_failure_for_test[uid] = failing_test_ids

        # Build summary per test (every test appears, even with zero counts)
        test_to_summary: dict[int, NextTestSummary] = {}
        for test in self.course.tests:
            test_to_summary[test.id] = NextTestSummary(
                test_number=test.running_number,
                test_title=test.title,
                up_next_count=0,
                second_plus_try_count=0,
            )

        # Tally counts per test
        user_next_test_tally: dict[int, list[int]] = {}  # test_id -> [user_ids]
        for uid in participant_user_ids:
            next_test_id = user_next_test_id.get(uid)
            if next_test_id is not None:
                if next_test_id not in user_next_test_tally:
                    user_next_test_tally[next_test_id] = []
                user_next_test_tally[next_test_id].append(uid)

        for test_id, user_ids in user_next_test_tally.items():
            if test_id in test_to_summary:
                summary = test_to_summary[test_id]
                summary.up_next_count = len(user_ids)
                # Count how many of those users have any failure for this test
                second_plus = sum(
                    1 for uid in user_ids
                    if test_id in user_has_failure_for_test.get(uid, set())
                )
                summary.second_plus_try_count = second_plus

        return sorted(test_to_summary.values(), key=lambda s: s.test_number)
