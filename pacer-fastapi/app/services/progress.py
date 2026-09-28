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
    failed_tests: int = 0  # legacy name, will hold "test failures" total
    total_tests: int = 0
    next_unit: str = ""
    next_test: str = ""
    course_runs_count: int = 1
    total_test_failures: int = 0  # Total failed sittings across all tests (whole history)
    open_failures: int | None = None  # Failed sittings of next test; None if no next test
    days_since_last_attended: int | None = None  # Whole days since last attended test; None=never attended
    has_future_registration: bool = False  # Has any registration for a future date


@dataclass
class NextTestSummaryRow:
    """Summary row for next-test distribution table."""
    test_number: int
    test_title: str
    up_next: int = 0  # How many participants have this test as their next test
    second_plus_try: int = 0  # Of those, how many have at least one failed sitting of it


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

    def _get_non_demo_test_date_ids(self) -> set[int]:
        """Get all test date IDs belonging to non-Demo runs of this course."""
        rows = (
            self.db.query(TestDate.id)
            .join(TestDate.course_run)
            .filter(
                CourseRun.course_id == self.course.id,
                CourseRun.status != "demo",
            )
            .all()
        )
        return {r[0] for r in rows}

    def _get_all_registrations_for_user(self, user_id: int) -> list[TestRegistration]:
        """Get all test registrations for a user via non-Demo test dates."""
        non_demo_ids = self._get_non_demo_test_date_ids()
        if not non_demo_ids:
            return []
        return (
            self.db.query(TestRegistration)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_date_id.in_(non_demo_ids),
            )
            .all()
        )

    def _compute_total_test_failures(self, user_id: int) -> int:
        """Count total failed sittings across all tests and all runs.

        A "failed sitting" = a test the student attended and was graded as failing.
        Failing the same test twice counts as two; a test that was failed and later
        passed still counts those failures.
        """
        registrations = self._get_all_registrations_for_user(user_id)
        count = 0
        for reg in registrations:
            if reg.result and reg.result.attended and reg.result.passed is False:
                count += 1
        return count

    def _compute_open_failures(self, user_id: int, next_test: Test | None) -> int | None:
        """Count failed sittings of the participant's next test.

        Returns None if the participant has no next test (has passed everything).
        """
        if next_test is None:
            return None
        registrations = self._get_all_registrations_for_user(user_id)
        count = 0
        for reg in registrations:
            if reg.test_id == next_test.id and reg.result and reg.result.attended and reg.result.passed is False:
                count += 1
        return count

    def _compute_next_test(self, user_id: int) -> Test | None:
        """Return the participant's next test (lowest-numbered with no passing result).

        A passing result requires attendance == True and passed == True.
        """
        course_tests = self.course.tests  # already ordered by running_number

        for test in course_tests:
            # Check all registrations/results for this user for this test
            # (across all runs, not just current)
            regs = (
                self.db.query(TestRegistration)
                .filter(
                    TestRegistration.user_id == user_id,
                    TestRegistration.test_id == test.id,
                )
                .all()
            )
            passed = False
            for reg in regs:
                if reg.result and reg.result.attended and reg.result.passed is True:
                    passed = True
                    break

            if not passed:
                return test

        return None  # All tests passed

    def _compute_days_since_last_attended(self, user_id: int) -> int | None:
        """Count whole days since the most recent attended test.

        Returns None if the participant has never attended a test.
        Only counts tests with a result where attended=True.
        """
        registrations = self._get_all_registrations_for_user(user_id)
        last_attended_dt: datetime | None = None

        for reg in registrations:
            if reg.result and reg.result.attended:
                # The test was taken on the scheduled_at date of the test_date
                test_date_dt = reg.test_date.scheduled_at
                if last_attended_dt is None or test_date_dt > last_attended_dt:
                    last_attended_dt = test_date_dt

        if last_attended_dt is None:
            return None

        now = datetime.now(tz=BERLIN_TZ)
        # Ensure both have timezone info
        if last_attended_dt.tzinfo is None:
            last_attended_dt = last_attended_dt.replace(tzinfo=BERLIN_TZ)

        delta = now - last_attended_dt
        return delta.days

    def _compute_has_future_registration(self, user_id: int) -> bool:
        """Check if participant has any registration for a future date.

        Returns True when at least one registration is for an upcoming date.
        Only considers non-Demo test dates.
        """
        registrations = self._get_all_registrations_for_user(user_id)
        now = datetime.now(tz=BERLIN_TZ)

        for reg in registrations:
            scheduled = reg.test_date.scheduled_at
            if scheduled.tzinfo is None:
                scheduled = scheduled.replace(tzinfo=BERLIN_TZ)
            if scheduled > now:
                return True

        return False

    def get_run_participant_overview(
        self, course_run_id: int
    ) -> tuple[list[ParticipantInfo], list[NextTestSummaryRow]]:
        """Return overview of participants enrolled in a specific run.

        Returns (participants, next_test_summary_rows) where the summary has one
        row per course test showing up-next and 2nd-plus-try counts.

        Excludes staff-role users and enrolments in Demo runs from the figures.
        Each participant's progress is aggregated across all runs they've been enrolled in.
        """
        from app.models import CourseUser, User

        # Get the current run to check if it's a demo run
        current_run = self.db.get(CourseRun, course_run_id)
        if not current_run:
            return [], []

        # Get enrollments for this specific run
        enrollments = (
            self.db.query(CourseRunEnrollment).filter(CourseRunEnrollment.course_run_id == course_run_id).all()
        )

        # Get user_ids enrolled in this run
        enrolled_user_ids = list({e.user_id for e in enrollments})

        participants: list[ParticipantInfo] = []
        next_test_by_participant: dict[str, Test | None] = {}  # email -> next test for summary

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

            # Total passed tests (across ALL runs via non-Demo dates)
            registrations = self._get_all_registrations_for_user(user_id)
            passed_test_ids: set[int] = set()
            for reg in registrations:
                if reg.result and reg.result.passed:
                    passed_test_ids.add(reg.test_id)

            # Compute new metrics
            total_test_failures = self._compute_total_test_failures(user_id)
            next_test = self._compute_next_test(user_id)
            open_failures = self._compute_open_failures(user_id, next_test)
            days_since_last_attended = self._compute_days_since_last_attended(user_id)
            has_future_registration = self._compute_has_future_registration(user_id)

            # Track for summary
            next_test_by_participant[user.email] = next_test

            # Find next unit (first not-completed unit) - kept for internal/status calculation
            next_unit = ""
            for ui in unit_infos:
                if ui.status not in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE):
                    next_unit = ui.unit.title
                    break

            # Find next test title string (kept for backward compat)
            next_test_str = next_test.title if next_test else ""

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
                    passed_tests=len(passed_test_ids),
                    total_tests=len(test_infos),
                    failed_tests=total_test_failures,  # legacy name = total failures now
                    next_unit=next_unit,
                    next_test=next_test_str,
                    course_runs_count=runs_count,
                    total_test_failures=total_test_failures,
                    open_failures=open_failures,
                    days_since_last_attended=days_since_last_attended,
                    has_future_registration=has_future_registration,
                )
            )

        # Build next-test summary table (one row per course test)
        summary_rows: list[NextTestSummaryRow] = []
        for test in self.course.tests:
            up_next_count = 0
            second_plus_try_count = 0
            for p in participants:
                # Find the next test for this participant
                p_next_test = next_test_by_participant.get(p.email)
                if p_next_test and p_next_test.id == test.id:
                    up_next_count += 1
                    # Check if they have at least one failed sitting of this test
                    if self._compute_total_failures_for_test(p.user_id, test.id) > 0:
                        second_plus_try_count += 1

            summary_rows.append(
                NextTestSummaryRow(
                    test_number=test.running_number,
                    test_title=test.title,
                    up_next=up_next_count,
                    second_plus_try=second_plus_try_count,
                )
            )

        return participants, summary_rows

    def _compute_total_failures_for_test(self, user_id: int, test_id: int) -> int:
        """Count failed sittings for a specific test for a user."""
        registrations = self._get_all_registrations_for_user(user_id)
        count = 0
        for reg in registrations:
            if reg.test_id == test_id and reg.result and reg.result.attended and reg.result.passed is False:
                count += 1
        return count
