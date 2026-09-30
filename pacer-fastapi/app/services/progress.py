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
            "registered_not_graded": "Pending grade",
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


@dataclass
class RunParticipantInfo:
    """Per-participant figures for a single course run's overview."""

    user_id: int
    username: str
    email: str
    full_name: str
    completed_units: int
    total_units: int
    passed_tests: int
    total_tests: int
    total_failed_sittings: int
    open_failures: int | None
    days_since_last_attended: int | None
    registered_ahead: bool
    course_runs: int
    next_test: Test | None
    status: ParticipantStatus

    @property
    def status_label(self) -> str:
        return {"green": "On track", "yellow": "Behind", "red": "At risk"}[self.status.value]


@dataclass
class StudentRunEntry:
    """One course run the student is enrolled in, with their sequence in it."""

    run: CourseRun
    sequence: int


@dataclass
class StudentUnitEntry:
    """One of the student's units — finished, or started but not finished."""

    unit: Unit
    progress: UnitProgress
    finished: bool
    in_progress: bool


@dataclass
class StudentSitting:
    """One test registration, together with its recorded result if any."""

    test: Test
    test_date: TestDate
    registration: TestRegistration
    result: TestResult | None


@dataclass
class StudentDetail:
    """A student's whole history in one course, as seen by an instructor."""

    user_id: int
    username: str
    email: str
    pace: str
    runs: list[StudentRunEntry]
    completed_units: int
    total_units: int
    passed_tests: int
    total_tests: int
    total_failed_sittings: int
    open_failures: int | None
    days_since_last_attended: int | None
    registered_ahead: bool
    next_test: Test | None
    status: ParticipantStatus
    finished_units: list[StudentUnitEntry]
    in_progress_units: list[StudentUnitEntry]
    sittings: list[StudentSitting]

    @property
    def status_label(self) -> str:
        return {"green": "On track", "yellow": "Behind", "red": "At risk"}[self.status.value]


@dataclass
class RunNextTestSummary:
    """Per-test next-test distribution for one course run's participants."""

    test: Test
    up_next: int
    second_plus_tries: int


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
        # Attendance is authoritative: a recorded absence is a test not taken,
        # whatever else is stored against it.
        if result and not result.attended:
            if due_date is None or now < due_date:
                return TestStatus.NOT_YET_DUE
            return TestStatus.OVERDUE
        if result and result.passed is True:
            if due_date and registration and registration.test_date.scheduled_at > due_date:
                return TestStatus.PASSED_LATE
            return TestStatus.PASSED_ON_TIME
        if result and result.passed is False:
            return TestStatus.FAILED
        # Registered or attended but no pass/fail recorded yet (a bare score
        # is not a pass/fail decision).
        if result or registration:
            return TestStatus.REGISTERED_NOT_GRADED
        if due_date is None or now < due_date:
            return TestStatus.NOT_YET_DUE
        return TestStatus.OVERDUE

    def _user_enrolled_runs(self, user_id: int) -> list[CourseRun]:
        """Every run of this course the user is enrolled in (ordered by sequence)."""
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
        return [e.course_run for e in enrollments]

    def _user_enrolled_runs_excluding_demo(self, user_id: int) -> list[CourseRun]:
        """Enrolled runs of this course, with Demo runs excluded (Requirement 6)."""
        return [r for r in self._user_enrolled_runs(user_id) if r.status != "demo"]

    def get_unit_progress_for_user(self, user_id: int, exclude_demo: bool = False) -> list[UnitInfo]:
        """Return UnitInfo list for a participant."""
        now = datetime.now(tz=BERLIN_TZ)

        # Get enrollments and their runs
        runs = (
            self._user_enrolled_runs_excluding_demo(user_id)
            if exclude_demo
            else self._user_enrolled_runs(user_id)
        )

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

    def get_test_progress_for_user(self, user_id: int, exclude_demo: bool = False) -> list[TestInfo]:
        """Return TestInfo list for a participant."""
        now = datetime.now(tz=BERLIN_TZ)

        runs = (
            self._user_enrolled_runs_excluding_demo(user_id)
            if exclude_demo
            else self._user_enrolled_runs(user_id)
        )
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
        registrations_query = (
            self.db.query(TestRegistration)
            .filter(TestRegistration.user_id == user_id)
            .join(TestRegistration.test)
            .filter(Test.course_id == self.course.id)
        )
        if exclude_demo:
            registrations_query = (
                registrations_query
                .join(TestDate, TestDate.id == TestRegistration.test_date_id)
                .join(CourseRun, CourseRun.id == TestDate.course_run_id)
                .filter(CourseRun.status != "demo")
            )
        registrations = registrations_query.all()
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

    def _user_course_registrations(self, user_id: int) -> list[TestRegistration]:
        """All of the user's registrations for this course's tests, excluding Demo runs."""
        return (
            self.db.query(TestRegistration)
            .join(TestDate, TestDate.id == TestRegistration.test_date_id)
            .join(CourseRun, CourseRun.id == TestDate.course_run_id)
            .join(Test, Test.id == TestRegistration.test_id)
            .filter(
                TestRegistration.user_id == user_id,
                Test.course_id == self.course.id,
                CourseRun.status != "demo",
            )
            .all()
        )

    def _user_failed_sittings(self, user_id: int) -> list[TestRegistration]:
        """Registrations the user attended and was graded as failing."""
        return [
            r
            for r in self._user_course_registrations(user_id)
            if r.result is not None and r.result.attended and r.result.passed is False
        ]

    def _next_test_for_user(self, user_id: int) -> Test | None:
        """Lowest-numbered course test with no recorded passing result, or None."""
        passed_ids = {
            r.test_id
            for r in self._user_course_registrations(user_id)
            if r.result is not None and r.result.attended and r.result.passed is True
        }
        return next((t for t in self.course.tests if t.id not in passed_ids), None)

    def get_run_overview(self, course_run: CourseRun) -> list[RunParticipantInfo]:
        """Return per-participant figures for the participants enrolled in one run."""
        enrollments = (
            self.db.query(CourseRunEnrollment)
            .filter(CourseRunEnrollment.course_run_id == course_run.id)
            .order_by(CourseRunEnrollment.enrolled_at)
            .all()
        )

        participants: list[RunParticipantInfo] = []
        for enrollment in enrollments:
            user = enrollment.user
            # Staff-role users never appear on any run's overview (Requirement 6).
            if user.is_staff:
                continue
            # Figures aggregate across the runs the user is enrolled in,
            # excluding Demo runs so they never leak into a real run's
            # figures (Requirements 2 and 6).
            unit_infos = self.get_unit_progress_for_user(user.id, exclude_demo=True)
            test_infos = self.get_test_progress_for_user(user.id, exclude_demo=True)
            course_runs_count = len(self._user_enrolled_runs_excluding_demo(user.id))

            overdue_units = sum(
                1
                for ui in unit_infos
                if ui.status in (UnitStatus.NOT_STARTED, UnitStatus.BEHIND)
            )
            overdue_tests = sum(1 for ti in test_infos if ti.status == TestStatus.OVERDUE)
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
            registrations = self._user_course_registrations(user.id)
            failed_sittings = self._user_failed_sittings(user.id)
            total_failed_sittings = len(failed_sittings)
            next_test = self._next_test_for_user(user.id)
            open_failures: int | None
            if next_test is None:
                open_failures = None
            else:
                open_failures = sum(
                    1 for r in failed_sittings if r.test_id == next_test.id
                )
            now = datetime.now(tz=BERLIN_TZ)
            today = now.date()
            attended_dates = [
                r.test_date.scheduled_at
                for r in registrations
                if r.result is not None and r.result.attended
            ]
            days_since_last_attended = (
                (today - max(attended_dates).date()).days if attended_dates else None
            )
            registered_ahead = any(
                r.test_date.scheduled_at.date() > today for r in registrations
            )

            if overdue_units >= 4 or overdue_tests >= 2:
                status = ParticipantStatus.RED
            elif overdue_units >= 2 or overdue_tests >= 1:
                status = ParticipantStatus.YELLOW
            else:
                status = ParticipantStatus.GREEN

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
                    total_failed_sittings=total_failed_sittings,
                    open_failures=open_failures,
                    days_since_last_attended=days_since_last_attended,
                    registered_ahead=registered_ahead,
                    course_runs=course_runs_count,
                    next_test=next_test,
                    status=status,
                )
            )

        return participants

    def get_student_detail(self, user_id: int) -> StudentDetail:
        """A student's headline figures and full history in this course.

        The headline figures are computed exactly like the run overview's
        (figures aggregate across enrolled runs, Demo runs excluded), so the
        two views always agree.
        """
        from app.models import CourseUser

        user = self.db.get(User, user_id)
        if user is None:
            raise ValueError(f"Unknown user {user_id}")
        course_user = (
            self.db.query(CourseUser)
            .filter(CourseUser.user_id == user_id, CourseUser.course_id == self.course.id)
            .first()
        )
        pace = course_user.pace if course_user else "normal"

        # Course runs the student is enrolled in, with their sequence in each.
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
        runs = [
            StudentRunEntry(run=e.course_run, sequence=e.sequence)
            for e in enrollments
            if e.course_run.status != "demo"
        ]

        unit_infos = self.get_unit_progress_for_user(user_id, exclude_demo=True)
        test_infos = self.get_test_progress_for_user(user_id, exclude_demo=True)

        finished_units = [
            StudentUnitEntry(unit=ui.unit, progress=ui.progress, finished=True, in_progress=False)
            for ui in unit_infos
            if ui.progress is not None and ui.progress.finished_at is not None
        ]
        in_progress_units = [
            StudentUnitEntry(unit=ui.unit, progress=ui.progress, finished=False, in_progress=True)
            for ui in unit_infos
            if ui.progress is not None
            and ui.progress.started_at is not None
            and ui.progress.finished_at is None
        ]

        # Full test history: every registration for this course's tests.
        registrations = (
            self.db.query(TestRegistration)
            .join(TestDate, TestDate.id == TestRegistration.test_date_id)
            .join(Test, Test.id == TestRegistration.test_id)
            .filter(
                TestRegistration.user_id == user_id,
                Test.course_id == self.course.id,
            )
            .order_by(TestDate.scheduled_at)
            .all()
        )
        sittings = [
            StudentSitting(test=r.test, test_date=r.test_date, registration=r, result=r.result)
            for r in registrations
        ]

        overdue_units = sum(
            1
            for ui in unit_infos
            if ui.status in (UnitStatus.NOT_STARTED, UnitStatus.BEHIND)
        )
        overdue_tests = sum(1 for ti in test_infos if ti.status == TestStatus.OVERDUE)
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

        failed_sittings = self._user_failed_sittings(user_id)
        next_test = self._next_test_for_user(user_id)
        open_failures: int | None
        if next_test is None:
            open_failures = None
        else:
            open_failures = sum(1 for r in failed_sittings if r.test_id == next_test.id)

        course_regs = self._user_course_registrations(user_id)
        today = datetime.now(tz=BERLIN_TZ).date()
        attended_dates = [
            r.test_date.scheduled_at
            for r in course_regs
            if r.result is not None and r.result.attended
        ]
        days_since_last_attended = (
            (today - max(attended_dates).date()).days if attended_dates else None
        )
        registered_ahead = any(
            r.test_date.scheduled_at.date() > today for r in course_regs
        )

        if overdue_units >= 4 or overdue_tests >= 2:
            status = ParticipantStatus.RED
        elif overdue_units >= 2 or overdue_tests >= 1:
            status = ParticipantStatus.YELLOW
        else:
            status = ParticipantStatus.GREEN

        return StudentDetail(
            user_id=user_id,
            username=user.username,
            email=user.email,
            pace=pace,
            runs=runs,
            completed_units=completed_units,
            total_units=len(unit_infos),
            passed_tests=passed_tests,
            total_tests=len(test_infos),
            total_failed_sittings=len(failed_sittings),
            open_failures=open_failures,
            days_since_last_attended=days_since_last_attended,
            registered_ahead=registered_ahead,
            next_test=next_test,
            status=status,
            finished_units=finished_units,
            in_progress_units=in_progress_units,
            sittings=sittings,
        )

    def get_run_next_test_summary(self, course_run: CourseRun) -> list[RunNextTestSummary]:
        """For each course test in order, how many of this run's participants
        have it as their next test, and of those, how many have failed it before.
        """
        participants = self.get_run_overview(course_run)
        summary: list[RunNextTestSummary] = []
        for test in self.course.tests:
            up_next = [
                p
                for p in participants
                if p.next_test is not None and p.next_test.id == test.id
            ]
            summary.append(
                RunNextTestSummary(
                    test=test,
                    up_next=len(up_next),
                    second_plus_tries=sum(
                        1 for p in up_next if (p.open_failures or 0) > 0
                    ),
                )
            )
        return summary
