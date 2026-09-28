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


@dataclass
class NextTestSummaryRow:
    """One row in the next-test summary table."""
    test: Test
    up_next_count: int = 0       # How many participants have this test next
    second_plus_try_count: int = 0  # Of those, how many have at least one failed sitting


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
    failed_tests: int = 0
    total_tests: int = 0
    next_unit: str = ""
    next_test: str = ""
    course_runs_count: int = 1
    # New fields for richer per-student metrics (Requirement)
    total_failed_sittings: int = 0          # Total failed sittings across all tests
    open_failures: int | None = None         # Failed sittings of next test (None if no next test)
    days_since_last_attended: int | None = None  # Days since last attended test
    has_future_registration: bool = False   # Has any registration for a future date
    next_test_id: int | None = None         # ID of the next test (for summary computation)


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
        # Requirement 1 & 2: Failed ONLY when attended AND graded as fail.
        # Absence (attended=False) is treated as a test not taken at all.
        if result and result.attended:
            if result.passed is True:
                if due_date and registration and registration.test_date.scheduled_at > due_date:
                    return TestStatus.PASSED_LATE
                return TestStatus.PASSED_ON_TIME
            elif result.passed is False:
                # Attended AND failing result recorded → FAILED
                return TestStatus.FAILED
            else:
                # Attended but no pass/fail decision recorded → pending grade (Req 3)
                return TestStatus.PENDING_GRADE
        
        # If attended=False, the student didn't take the test at all.
        # Treat it exactly like a never-registered test: apply due-date logic (Req 2).
        
        # Registration exists but no result recorded → awaiting grade. Also applies when
        # a registration has a result with attended=False — we treat that as "no record" 
        # for the purpose of status determination.
        if registration and not result:
            return TestStatus.PENDING_GRADE
        
        # No registration (or treated as such) → standard due-date logic (Req 5)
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

            overdue_units = sum(1 for ui in unit_infos if ui.status in (UnitStatus.NOT_STARTED, UnitStatus.BEHIND))
            overdue_tests = sum(1 for ti in test_infos if ti.status == TestStatus.OVERDUE)
            completed_units = sum(
                1 for ui in unit_infos if ui.status in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE)
            )
            passed_tests = sum(
                1 for ti in test_infos if ti.status in (TestStatus.PASSED_ON_TIME, TestStatus.PASSED_LATE)
            )
            failed_tests = sum(1 for ti in test_infos if ti.status == TestStatus.FAILED)

            # Find next unit (first not-completed unit)
            next_unit = ""
            for ui in unit_infos:
                if ui.status not in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE):
                    next_unit = ui.unit.title
                    break

            # Find next test (first not-passed/not-failed test)
            next_test = ""
            for ti in test_infos:
                if ti.status not in (
                    TestStatus.PASSED_ON_TIME,
                    TestStatus.PASSED_LATE,
                    TestStatus.FAILED,
                ):
                    next_test = ti.test.title
                    break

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
                    failed_tests=failed_tests,
                    next_unit=next_unit,
                    next_test=next_test,
                )
            )

        return participants

    def _count_enrolled_runs(self, user_id: int) -> int:
        """Count the number of non-Demo runs a participant is enrolled in for this course.

        Requirement 6b: Demo-run enrollments should not contribute to progression figures.
        """
        return (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user_id,
                CourseRun.course_id == self.course.id,
                CourseRun.status != "demo",  # Exclude demo runs
            )
            .count()
        )

    def _non_demo_test_date_ids(self) -> set[int]:
        """Return IDs of all test dates belonging to non-Demo runs of this course."""
        rows = (
            self.db.query(TestDate.id)
            .join(TestDate.course_run)
            .filter(
                CourseRun.course_id == self.course.id,
                CourseRun.status != "demo",
            )
            .all()
        )
        return {row[0] for row in rows}

    def _get_all_registrations_for_user(self, user_id: int) -> list[TestRegistration]:
        """Get all non-Demo test registrations for a user in this course."""
        test_date_ids = self._non_demo_test_date_ids()
        if not test_date_ids:
            return []
        return (
            self.db.query(TestRegistration)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_date_id.in_(test_date_ids),
            )
            .all()
        )

    def _compute_total_failed_sittings(self, user_id: int) -> int:
        """Count total number of failed sittings (attended + passed=False) across all tests."""
        registrations = self._get_all_registrations_for_user(user_id)
        count = 0
        for reg in registrations:
            if reg.result and reg.result.attended and reg.result.passed is False:
                count += 1
        return count

    def _compute_failed_sittings_for_test(self, user_id: int, test_id: int) -> int:
        """Count failed sittings for a specific test."""
        registrations = self._get_all_registrations_for_user(user_id)
        count = 0
        for reg in registrations:
            if reg.test_id == test_id and reg.result and reg.result.attended and reg.result.passed is False:
                count += 1
        return count

    def _compute_days_since_last_attended(self, user_id: int) -> int | None:
        """Compute days since the most recent attended test.
        
        Returns None if the user has never attended a test.
        Uses all non-Demo registrations in this course (whole history).
        """
        registrations = self._get_all_registrations_for_user(user_id)
        last_attended_dt: datetime | None = None
        for reg in registrations:
            if reg.result and reg.result.attended:
                # Use the test date as when they attended
                scheduled = reg.test_date.scheduled_at
                if last_attended_dt is None or scheduled > last_attended_dt:
                    last_attended_dt = scheduled
        
        if last_attended_dt is None:
            return None
        
        now = datetime.now(tz=BERLIN_TZ)
        # If the test date has no timezone info, add it
        if last_attended_dt.tzinfo is None:
            last_attended_dt = last_attended_dt.replace(tzinfo=BERLIN_TZ)
        delta = now - last_attended_dt
        return delta.days

    def _has_future_registration(self, user_id: int) -> bool:
        """Check if user has any registration for a future test date."""
        registrations = self._get_all_registrations_for_user(user_id)
        now = datetime.now(tz=BERLIN_TZ)
        for reg in registrations:
            scheduled = reg.test_date.scheduled_at
            if scheduled.tzinfo is None:
                scheduled = scheduled.replace(tzinfo=BERLIN_TZ)
            if scheduled > now:
                return True
        return False

    def _find_next_test(self, user_id: int) -> Test | None:
        """Find the lowest-numbered test with no recorded passing result."""
        tests = (
            self.db.query(Test)
            .filter(Test.course_id == self.course.id)
            .order_by(Test.running_number)
            .all()
        )
        
        for test in tests:
            # Check if the user has a passing result for this test
            passed = False
            registrations = self._get_all_registrations_for_user(user_id)
            for reg in registrations:
                if reg.test_id == test.id and reg.result:
                    if reg.result.attended and reg.result.passed is True:
                        passed = True
                        break
            if not passed:
                return test
        
        return None

    def get_run_participant_overview(self, course_run_id: int) -> list[ParticipantInfo]:
        """Return overview of participants enrolled in a specific run.

        Excludes staff-role users and enrolments in Demo runs from the figures.
        Each participant's progress is aggregated across all runs they've been enrolled in.
        """
        from app.models import CourseUser, User

        # Get the current run to check if it's a demo run
        current_run = self.db.get(CourseRun, course_run_id)
        if not current_run:
            return []

        # Get enrollments for this specific run
        enrollments = (
            self.db.query(CourseRunEnrollment).filter(CourseRunEnrollment.course_run_id == course_run_id).all()
        )

        # Get user_ids enrolled in this run
        enrolled_user_ids = list({e.user_id for e in enrollments})

        participants = []
        for user_id in enrolled_user_ids:
            user = self.db.get(User, user_id)
            if not user:
                continue

            # Requirement 6a: Exclude staff-role users
            if user.is_staff:
                continue

            # Get the course_user record for pace info
            cu = (
                self.db.query(CourseUser)
                .filter(
                    CourseUser.user_id == user_id,
                    CourseUser.course_id == self.course.id,
                )
                .first()
            )
            if not cu:
                continue

            unit_infos = self.get_unit_progress_for_user(user.id)
            test_infos = self.get_test_progress_for_user(user.id)

            overdue_units = sum(1 for ui in unit_infos if ui.status in (UnitStatus.NOT_STARTED, UnitStatus.BEHIND))
            overdue_tests = sum(1 for ti in test_infos if ti.status == TestStatus.OVERDUE)
            completed_units = sum(
                1 for ui in unit_infos if ui.status in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE)
            )

            # Compute passed_tests and failed_tests from existing logic
            # (failed_tests here means distinct tests whose latest attempt is a fail - kept for status)
            # But total_failed_sittings counts every failed sitting
            passed_test_ids: set[int] = set()
            failed_distinct_test_ids: set[int] = set()
            all_registrations = self._get_all_registrations_for_user(user_id)
            for reg in all_registrations:
                if reg.result:
                    if reg.result.passed:
                        passed_test_ids.add(reg.test_id)
                    elif reg.result.passed is False and reg.result.attended:
                        if reg.test_id not in passed_test_ids:
                            failed_distinct_test_ids.add(reg.test_id)
            
            passed_tests = len(passed_test_ids)
            failed_tests = len(failed_distinct_test_ids)  # Used for status computation

            # New metrics: total failed sittings (all failures, even if later passed)
            total_failed_sittings = self._compute_total_failed_sittings(user_id)

            # Find next test
            next_test_obj = self._find_next_test(user_id)
            next_test_id = next_test_obj.id if next_test_obj else None
            next_test_title = next_test_obj.title if next_test_obj else ""

            # Open failures: failed sittings of the next test (0 if never failed it, None if no next test)
            open_failures: int | None = None
            if next_test_id is not None:
                open_failures = self._compute_failed_sittings_for_test(user_id, next_test_id)
            # Note: if they have no next test (passed everything), open_failures stays None

            # Days since last attended
            days_since_last_attended = self._compute_days_since_last_attended(user_id)

            # Has future registration
            has_future_registration = self._has_future_registration(user_id)

            # Find next unit (first not-completed unit) - kept for internal use only
            next_unit = ""
            for ui in unit_infos:
                if ui.status not in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE):
                    next_unit = ui.unit.title
                    break

            if overdue_units >= 4 or overdue_tests >= 2:
                status = ParticipantStatus.RED
            elif overdue_units >= 2 or overdue_tests >= 1:
                status = ParticipantStatus.YELLOW
            else:
                status = ParticipantStatus.GREEN

            # Count course runs (Requirement 5)
            runs_count = self._count_enrolled_runs(user_id)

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
                    failed_tests=failed_tests,
                    next_unit=next_unit,
                    next_test=next_test_title,
                    course_runs_count=runs_count,
                    # New fields
                    total_failed_sittings=total_failed_sittings,
                    open_failures=open_failures,
                    days_since_last_attended=days_since_last_attended,
                    has_future_registration=has_future_registration,
                    next_test_id=next_test_id,
                )
            )

        return participants

    def get_run_next_test_summary(self, course_run_id: int) -> list[NextTestSummaryRow]:
        """Compute the next-test summary for all participants in a run.
        
        Returns one row per course test showing:
        - Up next: how many participants have this test as their next test
        - 2nd+ try: of those, how many have at least one failed sitting of it
        """
        # Get all course tests ordered by running_number
        tests = (
            self.db.query(Test)
            .filter(Test.course_id == self.course.id)
            .order_by(Test.running_number)
            .all()
        )
        
        # Initialize summary rows
        summary: dict[int, NextTestSummaryRow] = {}
        for test in tests:
            summary[test.id] = NextTestSummaryRow(test=test)
        
        # Get participants and their next tests
        participants = self.get_run_participant_overview(course_run_id)
        
        for p in participants:
            if p.next_test_id is None:
                # This participant has passed all tests — contributes to no test
                continue
            
            row = summary.get(p.next_test_id)
            if row is None:
                # Test not found (shouldn't happen)
                continue
            
            row.up_next_count += 1
            
            # Check if this participant has at least one failed sitting of this test
            failed_of_this = self._compute_failed_sittings_for_test(p.user_id, p.next_test_id)
            if failed_of_this > 0:
                row.second_plus_try_count += 1
        
        return [summary[tid] for tid in sorted(summary.keys())]
