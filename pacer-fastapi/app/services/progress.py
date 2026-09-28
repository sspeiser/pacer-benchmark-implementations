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
    failed_tests: int = 0
    next_unit: str | None = None
    next_test: str | None = None
    course_runs_count: int = 0
    username: str = ""
    # New fields for run overview metrics
    total_failed_sittings: int = 0
    open_failures: int | None = None  # None means no next test (passed everything)
    days_since_last_attended: int | None = None  # None means never attended a test
    has_future_registration: bool = False


@dataclass
class NextTestSummaryRow:
    test: Test
    up_next_count: int = 0  # How many participants have this as their next test
    retry_count: int = 0  # Of those, how many have at least one failed sitting
    # New fields for run overview metrics
    total_failed_sittings: int = 0
    open_failures: int | None = None  # None means no next test (passed everything)
    days_since_last_attended: int | None = None  # None means never attended a test
    has_future_registration: bool = False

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

    def _find_next_test(self, user_id: int) -> Test | None:
        """Find the lowest-numbered test for which the participant has no passing result.
        
        A passing result = attended AND passed=True for any registration of that test.
        Returns the Test if found, or None if all tests are passed (or no tests exist).
        """
        tests = (
            self.db.query(Test)
            .filter(Test.course_id == self.course.id)
            .order_by(Test.running_number)
            .all()
        )

        for test in tests:
            # Check if participant has a passing result for this test (in any of their registrations)
            regs = (
                self.db.query(TestRegistration)
                .filter(
                    TestRegistration.user_id == user_id,
                    TestRegistration.test_id == test.id,
                )
                .all()
            )
            has_passing = False
            for reg in regs:
                result = reg.result
                if result is not None and result.attended and result.passed == True:
                    has_passing = True
                    break
            if not has_passing:
                return test
        # All tests are passed (or no tests)
        return None

    def _count_total_failed_sittings(self, user_id: int) -> int:
        """Count total failed sittings across all runs for a user.
        
        A failed sitting = attended AND graded as failing.
        Each registration that meets this criteria counts once.
        """
        count = (
            self.db.query(TestRegistration)
            .join(TestRegistration.result)
            .join(TestRegistration.test)
            .filter(
                TestRegistration.user_id == user_id,
                Test.course_id == self.course.id,
                TestResult.attended == True,
                TestResult.passed == False,
            )
            .count()
        )
        return count

    def _count_failures_for_test(self, user_id: int, test_id: int) -> int:
        """Count failed sittings for a specific test across all runs."""
        count = (
            self.db.query(TestRegistration)
            .join(TestRegistration.result)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == test_id,
                TestResult.attended == True,
                TestResult.passed == False,
            )
            .count()
        )
        return count

    def _has_failures_for_test(self, user_id: int, test_id: int) -> bool:
        """Check if the user has at least one failed sitting for a specific test."""
        exists = (
            self.db.query(TestRegistration)
            .join(TestRegistration.result)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == test_id,
                TestResult.attended == True,
                TestResult.passed == False,
            )
            .first()
        ) is not None
        return exists

    def _get_days_since_last_attended(self, user_id: int) -> int | None:
        """Return the number of whole days since the most recent attended test.
        
        Returns None if the user has never attended a test.
        Only counts tests where attended=True (no-shows don't count).
        """
        now = datetime.now(tz=BERLIN_TZ)
        
        latest_reg = (
            self.db.query(TestRegistration)
            .join(TestRegistration.test_date)
            .join(TestRegistration.result)
            .join(TestRegistration.test)
            .filter(
                TestRegistration.user_id == user_id,
                Test.course_id == self.course.id,
                TestResult.attended == True,
            )
            .order_by(TestDate.scheduled_at.desc())
            .first()
        )
        
        if latest_reg is None:
            return None
        
        attended_dt = latest_reg.test_date.scheduled_at
        # Ensure timezone aware
        if attended_dt.tzinfo is None:
            attended_dt = attended_dt.replace(tzinfo=BERLIN_TZ)
        delta = now - attended_dt
        return delta.days

    def _has_future_registration(self, user_id: int) -> bool:
        """Check if the user has any registration for a test date in the future."""
        now = datetime.now(tz=BERLIN_TZ)
        
        exists = (
            self.db.query(TestRegistration)
            .join(TestRegistration.test_date)
            .filter(
                TestRegistration.user_id == user_id,
                TestDate.scheduled_at > now,
            )
            .first()
        ) is not None
        return exists

    def _build_next_test_summary(
        self, participants: list[ParticipantInfo], course_run_id: int
    ) -> list[NextTestSummaryRow]:
        """Build the next-test summary for the run overview.
        
        For each course test, count how many participants have it as their next
        test and how many of those have at least one failed sitting.
        """
        # Initialize summary rows - one per course test
        tests = (
            self.db.query(Test)
            .filter(Test.course_id == self.course.id)
            .order_by(Test.running_number)
            .all()
        )
        
        summary_rows: list[NextTestSummaryRow] = []
        for test in tests:
            summary_rows.append(NextTestSummaryRow(test=test))
        
        # Build a lookup by test id
        rows_by_test_id: dict[int, NextTestSummaryRow] = {row.test.id: row for row in summary_rows}
        
        # For each participant, find their next test and increment counts
        next_test_ids_for_participants: list[tuple[int, Test | None]] = []
        for p in participants:
            next_test = self._find_next_test(p.user_id)
            next_test_ids_for_participants.append((p.user_id, next_test))
        
        # Update up_next_count
        for user_id, next_test in next_test_ids_for_participants:
            if next_test is not None:
                row = rows_by_test_id.get(next_test.id)
                if row:
                    row.up_next_count += 1
        
        # Update retry_count: of those with this test as next, count failed sittings
        for user_id, next_test in next_test_ids_for_participants:
            if next_test is not None and self._has_failures_for_test(user_id, next_test.id):
                row = rows_by_test_id.get(next_test.id)
                if row:
                    row.retry_count += 1
        
        return summary_rows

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

            # Find next unit (first unit not yet completed)
            next_unit: str | None = None
            for ui in unit_infos:
                if ui.status not in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE):
                    next_unit = f"Unit {ui.unit.running_number}"
                    break

            # Find the participant's next test (needed for open_failures)
            next_test_obj = self._find_next_test(user.id)
            
            # Compute total failed sittings across all runs
            total_failed_sittings = self._count_total_failed_sittings(user.id)
            
            # Compute open failures: count of failed sittings for the next test
            if next_test_obj is not None:
                open_failures = self._count_failures_for_test(user.id, next_test_obj.id)
            else:
                open_failures = None  # No next test means passed everything
            
            # Days since last attended test
            days_since_last_attended = self._get_days_since_last_attended(user.id)
            
            # Check for future registrations
            has_future_registration = self._has_future_registration(user.id)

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
                    course_runs_count=self._count_non_demo_runs(user.id),
                    # New fields
                    total_failed_sittings=total_failed_sittings,
                    open_failures=open_failures,
                    days_since_last_attended=days_since_last_attended,
                    has_future_registration=has_future_registration,
                )
            )

        return participants

    def get_run_participant_overview_with_summary(
        self, course_run_id: int
    ) -> tuple[list[ParticipantInfo], list[NextTestSummaryRow]]:
        """Return participant overview and next-test summary for a run."""
        participants = self.get_run_participant_overview(course_run_id)
        summary = self._build_next_test_summary(participants, course_run_id)
        return participants, summary
