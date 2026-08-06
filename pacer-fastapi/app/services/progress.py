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

    # New fields for run overview (Requirement 1-4)
    test_failures_count: int = 0  # Total failed sittings across all tests and runs
    open_failures: int | None = None  # Failed sittings of next test, or None if no next test
    last_attended_days_ago: int | None = None  # Days since last attended, or None if never attended
    has_registration_ahead: bool = False


@dataclass
class TestSummaryRow:
    """Summary row for a test in the run overview (Requirement 6)."""

    test: Test
    up_next_count: int  # How many participants have this as their next test
    second_plus_try_count: int  # Of those, how many have failed it before




# Dataclasses for student detail page
@dataclass
class CourseRunInfo:
    """Information about a course run the user is enrolled in."""

    course_run: CourseRun
    sequence: int  # The user's sequence in this run
    status: str  # active, completed, demo


@dataclass
class StudentDetailStats:
    """Statistics for the student detail page (same as run overview)."""

    course_runs: int  # Number of runs enrolled in
    pace: str
    units_completed: int
    units_total: int
    tests_passed: int
    tests_total: int
    test_failures: int  # Total failed sittings across all tests and runs
    open_failures: int | None  # Failed sittings of next test, or None if no next test
    days_since_last_attended: int | None  # Days since last attended a test, or None if never
    registered_ahead: bool  # Has registration for future test date
    next_test: str  # Title of the next test, or "—" if none
    overall_status: ParticipantStatus


@dataclass
class UnitProgressDetail:
    """Unit progress detail for a specific unit."""

    unit_number: int
    title: str
    status: str  # 'finished' or 'in progress'
    finish_date: date | None = None


@dataclass
class TestSittingInfo:
    """Test sitting information for the test history table."""

    test_number: int
    test_title: str
    test_date: datetime
    attendance: bool  # True if attended, False if not
    score: float | None  # Percentage as recorded, or None if no result
    passed: bool | None  # True/False if graded, None if awaiting result
    note: str = ""
    is_awaiting_result: bool = False  # No registration or no result yet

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

    # Helper methods for run overview metrics (Requirements 1-4)

    def _count_total_failed_sittings(self, user_id: int) -> int:
        """Count total failed sittings (attended and graded as fail) for a user.

        Requirement 1: Counts ALL failed sittings across all tests and runs in the course.
        A test that was failed twice counts as two; a test that was failed then passed
        still counts those failures.
        """

        # Get all registrations for this user's tests with results
        registrations = (
            self.db.query(TestRegistration)
            .join(TestRegistration.test)
            .filter(
                TestRegistration.user_id == user_id,
                Test.course_id == self.course.id,
            )
            .all()
        )

        # Count failed sittings: attended=True AND passed=False
        return sum(
            1
            for reg in registrations
            if reg.result and reg.result.attended is True and reg.result.passed is False
        )

    def _get_next_test_for_user(self, user_id: int) -> Test | None:
        """Get the lowest-numbered test the user has no passing result for.

        This matches the existing "next test" logic used elsewhere in Pacer.
        Returns None if the user has passed every test.
        """

        # Get tests the user has PASSED (attended and passed=True)
        registrations = (
            self.db.query(TestRegistration)
            .join(TestRegistration.test)
            .filter(
                TestRegistration.user_id == user_id,
                Test.course_id == self.course.id,
            )
            .all()
        )

        passed_test_ids: set[int] = set()
        for reg in registrations:
            if (
                reg.result
                and reg.result.attended is True
                and reg.result.passed is True
            ):
                passed_test_ids.add(reg.test_id)

        # Find the lowest-numbered test not yet passed
        for test in self.course.tests:
            if test.id not in passed_test_ids:
                return test
        return None

    def _count_open_failures(self, user_id: int, next_test: Test | None) -> int | None:
        """Count failed sittings of the user's next test.

        Requirement 2: Failed sittings of their next test. Returns a non-numeric
        value (None) if they have no next test.
        """
        if next_test is None:
            return None

        # Count registrations for this specific test where result.attended=True and passed=False
        return self.db.query(TestRegistration).join(TestResult).filter(
            TestRegistration.user_id == user_id,
            TestRegistration.test_id == next_test.id,
            TestResult.attended.is_(True),
            TestResult.passed.is_(False),
        ).count()

    def _get_days_since_last_attended(self, user_id: int) -> int | None:
        """Calculate days since most recent test the user attended.

        Requirement 3: Days since the most recent test they ATTENDED (not just registered).
        Returns None if never attended a test.
        """
        now = datetime.now(tz=BERLIN_TZ)

        # Find all registrations with results where attended=True, ordered by scheduled_at desc
        reg_with_results = (
            self.db.query(TestRegistration)
            .join(TestRegistration.test_date)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.result.has(),  # Has a result
            )
            .all()
        )

        last_attended: datetime | None = None
        for reg in reg_with_results:
            if reg.result and reg.result.attended is True:
                test_date = reg.test_date
                if test_date:
                    scheduled = test_date.scheduled_at.replace(tzinfo=BERLIN_TZ)
                    if last_attended is None or scheduled > last_attended:
                        last_attended = scheduled

        if last_attended is None:
            return None

        # Calculate whole days since last attended
        delta = now - last_attended
        return delta.days

    def _has_registration_ahead(self, user_id: int) -> bool:
        """Check if user has any registration for a test date in the future.

        Requirement 4: Returns True if at least one registration is for an upcoming date.
        A registration for a date already in the past does not count.
        """
        # Use naive datetime for comparison with scheduled_at (which is stored as naive)
        now = datetime.utcnow()

        # Find registrations with test dates scheduled after now
        return (
            self.db.query(TestRegistration)
            .join(TestRegistration.test_date)
            .filter(
                TestRegistration.user_id == user_id,
                TestDate.scheduled_at > now,
            )
            .first()
        ) is not None

    # Method for run overview with new metrics (Requirements 1-6)
    def get_run_participant_overview(
        self, course_run: CourseRun
    ) -> tuple[list[ParticipantInfo], list[TestSummaryRow]]:
        """Return overview scoped to the participants enrolled in one run.

        Returns a tuple of (participants_with_metrics, test_summary_rows).
        Participants include new metrics for the run overview page.
        """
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

            # Build participant info with new metrics using helper methods
            unit_infos = self.get_unit_progress_for_user(user.id)
            test_infos = self.get_test_progress_for_user(user.id)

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

            # Get next test for this user
            next_test = self._get_next_test_for_user(user.id)

            # Calculate new metrics using helper methods
            total_failed_sittings = self._count_total_failed_sittings(user.id)
            open_failures = self._count_open_failures(user.id, next_test)
            last_attended_days = self._get_days_since_last_attended(user.id)
            has_reg_ahead = self._has_registration_ahead(user.id)

            if overdue_units >= 4 or overdue_tests >= 2:
                status = ParticipantStatus.RED
            elif overdue_units >= 2 or overdue_tests >= 1:
                status = ParticipantStatus.YELLOW
            else:
                status = ParticipantStatus.GREEN

            participant_info = ParticipantInfo(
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
                course_run_count=course_run_count,
                # New fields for run overview (Requirements 1-4)
                test_failures_count=total_failed_sittings,
                open_failures=open_failures if next_test is not None else None,
                last_attended_days_ago=last_attended_days,
                has_registration_ahead=has_reg_ahead,
            )
            participants.append(participant_info)

        # Generate test summary rows (Requirement 6)
        test_summary_rows = self._get_test_summary_rows(course_run, participants)

        return participants, test_summary_rows

    def _get_test_summary_rows(
        self, course_run: CourseRun, participants: list[ParticipantInfo]
    ) -> list[TestSummaryRow]:
        """Generate summary rows for each test showing next-test distribution.

        Requirement 6: For each test of the course, show how many participants have it as their
        next test and how many of those have failed it before (2nd+ try).
        """
        # Get all tests for this course in order
        tests = self.course.tests

        summary_rows: list[TestSummaryRow] = []

        for test in tests:
            up_next_count = 0
            second_plus_try_count = 0

            for participant in participants:
                # Check if this is the participant's next test
                user_id = participant.user_id
                next_test = self._get_next_test_for_user(user_id)

                if next_test and next_test.id == test.id:
                    up_next_count += 1
                    # Count failed sittings for this test
                    failed_sittings = self._count_failed_sittings_for_test(user_id, test.id)
                    if failed_sittings > 0:
                        second_plus_try_count += 1

            summary_rows.append(
                TestSummaryRow(
                    test=test,
                    up_next_count=up_next_count,
                    second_plus_try_count=second_plus_try_count,
                )
            )

        return summary_rows

    def _count_failed_sittings_for_test(self, user_id: int, test_id: int) -> int:
        """Count failed sittings for a specific test by a user."""
        count = (
            self.db.query(TestRegistration)
            .join(TestResult)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == test_id,
                TestResult.attended.is_(True),
                TestResult.passed.is_(False),
            )
            .count()
        )
        return count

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

    # Methods for student detail page (Requirements 2-6)

    def get_course_runs_for_user(self, user_id: int) -> list[CourseRunInfo]:
        """Return all course runs the user is enrolled in."""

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

        result = []
        for enrollment in enrollments:
            course_run = enrollment.course_run
            result.append(
                CourseRunInfo(
                    course_run=course_run,
                    sequence=enrollment.sequence,
                    status=course_run.status,
                )
            )
        return result

    def get_student_detail_stats(self, user_id: int) -> StudentDetailStats:
        """Return statistics for the student detail page."""
        from app.models import CourseUser

        # Get pace from CourseUser
        cu = (
            self.db.query(CourseUser)
            .filter(CourseUser.user_id == user_id, CourseUser.course_id == self.course.id)
            .first()
        )
        pace = cu.pace if cu else "normal"

        # Get unit and test progress
        unit_infos = self.get_unit_progress_for_user(user_id)
        test_infos = self.get_test_progress_for_user(user_id)

        # Calculate statistics
        course_runs = (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user_id,
                CourseRun.course_id == self.course.id,
                CourseRun.status != "demo",
            )
            .count()
        )

        units_completed = sum(
            1 for ui in unit_infos if ui.status in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE)
        )
        units_total = len(unit_infos)

        tests_passed = sum(
            1 for ti in test_infos if ti.status in (TestStatus.PASSED_ON_TIME, TestStatus.PASSED_LATE)
        )
        tests_total = len(test_infos)

        # Get next test for calculating open failures and overall status
        next_test = self._get_next_test_for_user(user_id)

        total_failed_sittings = self._count_total_failed_sittings(user_id)
        open_failures = self._count_open_failures(user_id, next_test)
        last_attended_days = self._get_days_since_last_attended(user_id)
        has_reg_ahead = self._has_registration_ahead(user_id)

        # Calculate overall status based on overdue units and tests
        overdue_units = sum(
            1 for ui in unit_infos if ui.status in (UnitStatus.NOT_STARTED, UnitStatus.BEHIND)
        )
        overdue_tests = sum(1 for ti in test_infos if ti.status == TestStatus.OVERDUE)

        if overdue_units >= 4 or overdue_tests >= 2:
            overall_status = ParticipantStatus.RED
        elif overdue_units >= 2 or overdue_tests >= 1:
            overall_status = ParticipantStatus.YELLOW
        else:
            overall_status = ParticipantStatus.GREEN

        next_test_title = "—"
        if next_test:
            next_test_title = next_test.title

        return StudentDetailStats(
            course_runs=course_runs,
            pace=pace,
            units_completed=units_completed,
            units_total=units_total,
            tests_passed=tests_passed,
            tests_total=tests_total,
            test_failures=total_failed_sittings,
            open_failures=open_failures,
            days_since_last_attended=last_attended_days,
            registered_ahead=has_reg_ahead,
            next_test=next_test_title,
            overall_status=overall_status,
        )

    def get_unit_progress_details(self, user_id: int) -> tuple[list[UnitProgressDetail], list[UnitProgressDetail]]:
        """Return (finished_units, in_progress_units) for the student detail page.

        Finished units have a finish_date; in-progress are started but not finished.
        """
        unit_infos = self.get_unit_progress_for_user(user_id)

        finished: list[UnitProgressDetail] = []
        in_progress: list[UnitProgressDetail] = []

        for ui in unit_infos:
            if ui.progress and ui.status in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE):
                # Finished unit - include finish date
                finished.append(
                    UnitProgressDetail(
                        unit_number=ui.unit.running_number,
                        title=ui.unit.title,
                        status="finished",
                        finish_date=ui.progress.finished_at.date() if ui.progress.finished_at else None,
                    )
                )
            elif ui.status in (UnitStatus.IN_PROGRESS, UnitStatus.BEHIND):
                # In progress unit (started but not finished) - includes BEHIND units too
                in_progress.append(
                    UnitProgressDetail(
                        unit_number=ui.unit.running_number,
                        title=ui.unit.title,
                        status="in progress",
                    )
                )

        return finished, in_progress

    def get_test_history(self, user_id: int) -> list[TestSittingInfo]:
        """Return all test registrations (sittings) for the student detail page.

        Each registration shows the test date and recorded result if available.
        """

        # Get all registrations for this user's tests in this course
        registrations = (
            self.db.query(TestRegistration)
            .filter(TestRegistration.user_id == user_id)
            .join(TestRegistration.test)
            .filter(Test.course_id == self.course.id)
            .order_by(TestRegistration.registered_at)
            .all()
        )

        # Filter out demo runs for display purposes (but keep in stats)
        registrations = [
            reg for reg in registrations if reg.test_date.course_run.status != "demo"
        ]

        result = []
        for reg in registrations:
            test = reg.test
            test_date = reg.test_date

            # Determine the display date - use scheduled_at from TestDate
            sitting_date = test_date.scheduled_at if test_date else reg.registered_at

            attendance = False
            score = None
            passed = None
            note = ""
            is_awaiting_result = False

            if reg.result:
                attendance = reg.result.attended
                score = reg.result.percentage
                passed = reg.result.passed
                note = reg.result.notes or ""
            else:
                # No result recorded yet - awaiting a result
                is_awaiting_result = True

            result.append(
                TestSittingInfo(
                    test_number=test.running_number,
                    test_title=test.title,
                    test_date=sitting_date,
                    attendance=attendance,
                    score=score,
                    passed=passed,
                    note=note,
                    is_awaiting_result=is_awaiting_result,
                )
            )

        return result

