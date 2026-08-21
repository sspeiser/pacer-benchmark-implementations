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
    def css_class(self) -> str:
        return f"status-{self.value}"

    @property
    def label(self) -> str:
        return {"green": "On track", "yellow": "Behind", "red": "At risk"}[self.value]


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
    """Per-participant figures for one course run's enrolled roster.

    All test figures are computed over the participant's whole history in the
    course (every run they are or were enrolled in).
    """

    user_id: int
    username: str
    email: str
    full_name: str
    course_run_count: int
    completed_units: int
    total_units: int
    passed_tests: int
    total_tests: int
    # Total failed sittings: every test they attended and were graded as failing.
    total_failed_sittings: int
    # The participant's next test (lowest-numbered test with no recorded
    # passing result), or None when they have passed every test.
    next_test_id: int | None
    # Failed sittings of their next test; None when they have no next test.
    open_failures: int | None
    # Whole days since the most recent test they attended; None if never attended.
    days_since_last_attended: int | None
    # Whether they have any registration for a date still in the future.
    registered_ahead: bool
    status: ParticipantStatus


@dataclass
class RunTestSummary:
    """Next-test distribution of one run's participants, per course test."""

    test: Test
    up_next: int
    second_plus_try: int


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
        results: list[TestResult],
        now: datetime,
    ) -> TestStatus:
        # Results are aggregated by test number across every non-Demo run, so
        # a pass recorded in one run counts even if another run holds a
        # different result for the same test.
        #
        # Attendance is authoritative: a recorded absence is treated as a test
        # that was not taken — it can fall due and become overdue, but any
        # pass/fail value stored alongside an absence is ignored, and an
        # absence is never a failure. Only an attended test with a recorded
        # failing outcome is failed. An attended (or merely registered) test
        # with no pass/fail outcome recorded — even past its due date — is
        # awaiting a grade, never failed and never overdue.
        attending = [r for r in results if r.attended]
        if attending:
            passed = [r for r in attending if r.passed]
            if passed:
                if due_date and any(
                    r.test_registration is not None
                    and r.test_registration.test_date is not None
                    and r.test_registration.test_date.scheduled_at > due_date
                    for r in passed
                ):
                    return TestStatus.PASSED_LATE
                return TestStatus.PASSED_ON_TIME
            if any(r.passed is False for r in attending):
                return TestStatus.FAILED
            # Attended, but no pass/fail outcome recorded yet.
            return TestStatus.REGISTERED_NOT_GRADED
        if registration is None or any(not r.attended for r in results):
            # Never registered, or recorded as absent — a test not taken.
            if due_date is None or now < due_date:
                return TestStatus.NOT_YET_DUE
            return TestStatus.OVERDUE
        # Registered, but nothing recorded yet.
        return TestStatus.REGISTERED_NOT_GRADED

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

        # Build test registrations and results, aggregated by test number
        # across every run. Results recorded on a Demo run's test dates never
        # contribute to a real run's figures.
        registrations = (
            self.db.query(TestRegistration)
            .filter(TestRegistration.user_id == user_id)
            .join(TestRegistration.test)
            .filter(Test.course_id == self.course.id)
            .join(TestRegistration.test_date)
            .join(TestDate.course_run)
            .filter(CourseRun.status != "demo")
            .all()
        )
        reg_by_test: dict[int, TestRegistration] = {}
        for reg in registrations:
            # Keep the most recent
            if reg.test_id not in reg_by_test or reg.registered_at > reg_by_test[reg.test_id].registered_at:
                reg_by_test[reg.test_id] = reg

        results_by_test: dict[int, list[TestResult]] = {}
        for reg in registrations:
            if reg.result is not None:
                results_by_test.setdefault(reg.test_id, []).append(reg.result)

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
            status = self._calculate_test_status(test, due_date, registration, results_by_test.get(test.id, []), now)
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

    def _count_course_runs(self, user_id: int) -> int:
        """Number of the user's enrollments in this course's non-Demo runs."""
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

    def _user_registrations_by_test(self, user_id: int) -> dict[int, list[TestRegistration]]:
        """The user's registrations for this course's tests, grouped by test.

        Aggregated across every non-Demo run, so a student's whole history in
        the course is covered.
        """
        registrations = (
            self.db.query(TestRegistration)
            .filter(TestRegistration.user_id == user_id)
            .join(TestRegistration.test)
            .filter(Test.course_id == self.course.id)
            .join(TestRegistration.test_date)
            .join(TestDate.course_run)
            .filter(CourseRun.status != "demo")
            .all()
        )
        regs_by_test: dict[int, list[TestRegistration]] = {}
        for reg in registrations:
            regs_by_test.setdefault(reg.test_id, []).append(reg)
        return regs_by_test

    @staticmethod
    def _failed_sittings(registrations: list[TestRegistration]) -> int:
        """Sittings attended and graded as failing; an absence is never a failure."""
        return sum(
            1 for reg in registrations if reg.result is not None and reg.result.attended and reg.result.passed is False
        )

    @staticmethod
    def _aware(dt: datetime) -> datetime:
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=BERLIN_TZ)

    def _participant_test_figures(
        self, user_id: int, now: datetime
    ) -> tuple[int, int | None, int | None, int | None, bool]:
        """Whole-history test figures for one participant.

        Returns (total_failed_sittings, next_test_id, open_failures,
        days_since_last_attended, registered_ahead).
        """
        regs_by_test = self._user_registrations_by_test(user_id)

        total_failed_sittings = sum(self._failed_sittings(regs) for regs in regs_by_test.values())

        # Passed = an attended sitting with a recorded passing result, the same
        # notion of "passed" as TestStatus.
        passed_test_ids = {
            test_id
            for test_id, regs in regs_by_test.items()
            if any(r.result is not None and r.result.attended and r.result.passed for r in regs)
        }
        next_test = next((t for t in self.course.tests if t.id not in passed_test_ids), None)
        open_failures = None if next_test is None else self._failed_sittings(regs_by_test.get(next_test.id, []))

        # Most recent test actually attended (a no-show does not count).
        last_attended_at: datetime | None = None
        for regs in regs_by_test.values():
            for reg in regs:
                if reg.result is not None and reg.result.attended and reg.test_date is not None:
                    scheduled = self._aware(reg.test_date.scheduled_at)
                    if last_attended_at is None or scheduled > last_attended_at:
                        last_attended_at = scheduled
        days_since_last_attended = None if last_attended_at is None else (now.date() - last_attended_at.date()).days

        registered_ahead = any(
            reg.test_date is not None and self._aware(reg.test_date.scheduled_at) > now
            for regs in regs_by_test.values()
            for reg in regs
        )

        return (
            total_failed_sittings,
            next_test.id if next_test is not None else None,
            open_failures,
            days_since_last_attended,
            registered_ahead,
        )

    def get_run_participant_overview(self, course_run: CourseRun) -> list[RunParticipantInfo]:
        """Return the same per-participant figures, scoped to one run's enrolled roster.

        Staff users never appear on any run's overview, and an enrollment made
        in a Demo run contributes to no list or figure — not even on the Demo
        run's own overview.
        """
        now = datetime.now(tz=BERLIN_TZ)
        enrollments = (
            self.db.query(CourseRunEnrollment)
            .filter(CourseRunEnrollment.course_run_id == course_run.id)
            .order_by(CourseRunEnrollment.enrolled_at, CourseRunEnrollment.id)
            .all()
        )
        enrollments = [e for e in enrollments if not e.user.is_staff and course_run.status != "demo"]

        participants: list[RunParticipantInfo] = []
        for enrollment in enrollments:
            user = enrollment.user
            unit_infos = self.get_unit_progress_for_user(user.id)
            test_infos = self.get_test_progress_for_user(user.id)

            overdue_units = sum(1 for ui in unit_infos if ui.status in (UnitStatus.NOT_STARTED, UnitStatus.BEHIND))
            overdue_tests = sum(1 for ti in test_infos if ti.status == TestStatus.OVERDUE)
            if overdue_units >= 4 or overdue_tests >= 2:
                status = ParticipantStatus.RED
            elif overdue_units >= 2 or overdue_tests >= 1:
                status = ParticipantStatus.YELLOW
            else:
                status = ParticipantStatus.GREEN

            (
                total_failed_sittings,
                next_test_id,
                open_failures,
                days_since_last_attended,
                registered_ahead,
            ) = self._participant_test_figures(user.id, now)

            participants.append(
                RunParticipantInfo(
                    user_id=user.id,
                    username=user.username,
                    email=user.email,
                    full_name=user.full_name,
                    course_run_count=self._count_course_runs(user.id),
                    completed_units=sum(
                        1 for ui in unit_infos if ui.status in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE)
                    ),
                    total_units=len(unit_infos),
                    passed_tests=sum(
                        1 for ti in test_infos if ti.status in (TestStatus.PASSED_ON_TIME, TestStatus.PASSED_LATE)
                    ),
                    total_tests=len(test_infos),
                    total_failed_sittings=total_failed_sittings,
                    next_test_id=next_test_id,
                    open_failures=open_failures,
                    days_since_last_attended=days_since_last_attended,
                    registered_ahead=registered_ahead,
                    status=status,
                )
            )

        return participants

    def get_run_next_test_summary(self, participants: list[RunParticipantInfo]) -> list[RunTestSummary]:
        """For each test of the course, how many of the run's participants have
        it up next, and of those how many are on a second-or-later try."""
        summary: list[RunTestSummary] = []
        for test in self.course.tests:
            up_next = [p for p in participants if p.next_test_id == test.id]
            summary.append(
                RunTestSummary(
                    test=test,
                    up_next=len(up_next),
                    second_plus_try=sum(1 for p in up_next if p.open_failures is not None and p.open_failures > 0),
                )
            )
        return summary
