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
    # New fields for richer per-student metrics
    total_failed_sittings: int = 0
    open_failures: int | None = None  # None means no next test (passed everything)
    days_since_last_attended: int | None = None  # None means never attended
    has_future_registration: bool = False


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
            course_run_count=course_run_count,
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
            info = self._build_participant_info(user, pace)
            # Enrich with whole-history metrics
            info = self._enrich_with_history_metrics(user.id, info)
            participants.append(info)

        return participants

    def _get_all_registrations(self, user_id: int) -> list[TestRegistration]:
        """All non-demo test registrations for a user in this course.
        
        Uses whole history (all runs the user has ever been enrolled in,
        excluding demo runs which don't count towards progression).
        """
        registrations = (
            self.db.query(TestRegistration)
            .filter(TestRegistration.user_id == user_id)
            .join(TestRegistration.test)
            .filter(Test.course_id == self.course.id)
            .all()
        )
        # Exclude demo-run registrations
        return [
            reg for reg in registrations
            if reg.test_date.course_run.status != "demo"
        ]

    def _count_total_failed_sittings(self, user_id: int) -> int:
        """Count all failed sittings (attended + graded as failed) across whole history."""
        total = 0
        for reg in self._get_all_registrations(user_id):
            if reg.result and reg.result.attended and reg.result.passed is False:
                total += 1
        return total

    def _count_failed_sittings_for_test(self, user_id: int, test_id: int) -> int:
        """Count failed sittings for a specific test."""
        count = 0
        for reg in self._get_all_registrations(user_id):
            if reg.test_id == test_id and reg.result:
                if reg.result.attended and reg.result.passed is False:
                    count += 1
        return count

    def _days_since_last_attended(self, user_id: int) -> int | None:
        """Days since most recent attended test. None if never attended."""
        from datetime import time as dt_time
        
        now = datetime.now(tz=BERLIN_TZ)
        latest_scheduled_at: datetime | None = None
        
        for reg in self._get_all_registrations(user_id):
            if reg.result and reg.result.attended:
                # The attendance date is the test_date's scheduled_at
                scheduled = reg.test_date.scheduled_at
                # Normalize tz info
                if scheduled.tzinfo is None:
                    scheduled = scheduled.replace(tzinfo=BERLIN_TZ)
                if latest_scheduled_at is None or scheduled > latest_scheduled_at:
                    latest_scheduled_at = scheduled
        
        if latest_scheduled_at is None:
            return None
        
        # Calculate whole days elapsed
        today = now.date()
        attended_date = latest_scheduled_at.date()
        delta = today - attended_date
        return delta.days

    def _has_future_registration(self, user_id: int) -> bool:
        """Whether the user has any registration for a date in the future.
        
        Checks all non-demo registrations (consistent with whole-history
        filtering where demo runs don't count).
        """
        now = datetime.now(tz=BERLIN_TZ)
        
        all_registrations = self._get_all_registrations(user_id)
        
        for reg in all_registrations:
            scheduled = reg.test_date.scheduled_at
            # Ensure both datetimes are tz-aware for comparison
            if scheduled.tzinfo is None:
                scheduled = scheduled.replace(tzinfo=BERLIN_TZ)
            if scheduled > now:
                return True
        return False

    def _enrich_with_history_metrics(self, user_id: int, info: ParticipantInfo) -> ParticipantInfo:
        """Add historical metrics to participant info for run overview."""
        info.total_failed_sittings = self._count_total_failed_sittings(user_id)
        
        # Compute next test over whole history
        info.open_failures = self._open_failures_for_next_test(user_id, info)
        info.days_since_last_attended = self._days_since_last_attended(user_id)
        info.has_future_registration = self._has_future_registration(user_id)
        
        return info

    def _open_failures_for_next_test(self, user_id: int, info: ParticipantInfo) -> int | None:
        """Count failed sittings of the user's next test. None if no next test.
        
        Next test = lowest-numbered test with no passing result (whole history).
        """
        # Determine the next test
        next_test_id = self._determine_next_test_id(user_id)
        
        if next_test_id is None:
            return None  # Passed everything
        
        return self._count_failed_sittings_for_test(user_id, next_test_id)

    def _determine_next_test_id(self, user_id: int) -> int | None:
        """Find the lowest-numbered test with no passing result.
        
        Returns test ID or None if all tests are passed.
        Uses whole history (all non-demo registrations).
        """
        # Get set of passed test IDs
        passed_test_ids = set()
        for reg in self._get_all_registrations(user_id):
            if reg.result and reg.result.attended and reg.result.passed is True:
                passed_test_ids.add(reg.test_id)
        
        # Find lowest-numbered test not in passed set
        for test in self.course.tests:  # Already ordered by running_number
            if test.id not in passed_test_ids:
                return test.id
        
        return None  # All tests passed


@dataclass
class NextTestSummaryRow:
    """A row in the next-test summary table."""
    test: Test
    up_next_count: int = 0
    retry_count: int = 0


class RunOverviewSummary:
    """Summary data for a course run's overview page."""
    def __init__(self, db: Session, course_run: CourseRun):
        self.db = db
        self.course_run = course_run
        self.calc: ProgressCalculator | None = None  # Set later
        
    @property
    def calculator(self) -> ProgressCalculator:
        assert self.calc is not None, "calc must be set"
        return self.calc
    
    @calculator.setter
    def calculator(self, value: ProgressCalculator):
        self.calc = value

    def build_test_summaries(self) -> list[NextTestSummaryRow]:
        """Build the next-test summary rows.
        
        For each test of the course (in order), compute:
        - up_next: how many run participants have this test as their next test
        - retry: of those, how many have at least one failed sitting of it
        """
        course = self.course_run.course
        tests = course.tests  # Already ordered by running_number
        
        enrollments = (
            self.db.query(CourseRunEnrollment)
            .filter(CourseRunEnrollment.course_run_id == self.course_run.id)
            .all()
        )
        
        participant_user_ids = [e.user_id for e in enrollments if not e.user.is_staff]
        
        # Map: test_id -> (up_next_count, retry_count)
        summary_data: dict[int, tuple[int, int]] = {
            t.id: (0, 0) for t in tests
        }
        
        for user_id in participant_user_ids:
            next_test_id = self.calculator._determine_next_test_id(user_id)
            if next_test_id and next_test_id in summary_data:
                up_count, retry_count = summary_data[next_test_id]
                new_up = up_count + 1
                # Check if user has failed this test at least once
                failed_count = self.calculator._count_failed_sittings_for_test(user_id, next_test_id)
                new_retry = retry_count + (1 if failed_count > 0 else 0)
                summary_data[next_test_id] = (new_up, new_retry)
        
        rows = []
        for test in tests:
            up_next, retry = summary_data.get(test.id, (0, 0))
            rows.append(NextTestSummaryRow(test=test, up_next_count=up_next, retry_count=retry))
        
        return rows
