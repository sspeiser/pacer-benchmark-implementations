from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import Enum
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, selectinload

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


def _as_berlin(dt: datetime) -> datetime:
    """Interpret a stored datetime as Berlin time.

    Naive values are assumed to be Berlin wall-clock times (as the app stores
    them); aware values (e.g. seeded UTC fixtures) are converted.
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=BERLIN_TZ)
    return dt.astimezone(BERLIN_TZ)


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

    @property
    def label(self) -> str:
        return {
            ParticipantStatus.GREEN: "On track",
            ParticipantStatus.YELLOW: "Behind",
            ParticipantStatus.RED: "At risk",
        }[self]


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
    failed_tests: int


@dataclass
class ParticipantDetail:
    """Everything the instructor's per-participant (read-only) detail page shows.

    Figures are computed exactly as on a course run's overview so the page
    always matches what the overview shows for the same participant: unit and
    test progress across the participant's whole history in the course, with
    Demo-run enrollments excluded, as everywhere in Pacer.
    """

    user_id: int
    username: str
    email: str
    pace: str
    status: ParticipantStatus
    completed_units: int
    total_units: int
    passed_tests: int
    total_tests: int
    course_run_count: int
    total_failed_sittings: int
    open_failures: int | None
    days_since_last_attended: int | None
    registered_ahead: bool
    next_test: Test | None
    runs: list[CourseRunEnrollment]
    finished_units: list[UnitInfo]
    in_progress_units: list[UnitInfo]
    sittings: list[TestRegistration]


@dataclass
class RunParticipantInfo:
    """Per-participant figures shown on a single course run's overview."""

    user_id: int
    username: str
    email: str
    full_name: str
    pace: str
    status: ParticipantStatus
    completed_units: int
    total_units: int
    passed_tests: int
    total_tests: int
    course_run_count: int
    total_failed_sittings: int
    open_failures: int | None
    days_since_last_attended: int | None
    registered_ahead: bool
    next_test: Test | None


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
            # Attendance is authoritative: an absence is treated exactly as a
            # test that was not taken. Whatever else is stored against it, an
            # absent test is never reported as passed and never as failed.
            if not result.attended:
                if due_date is None or now < due_date:
                    return TestStatus.NOT_YET_DUE
                return TestStatus.OVERDUE
            # Attended: only a recorded pass-or-fail decides the outcome.
            if result.passed is True:
                if due_date and registration and registration.test_date.scheduled_at > due_date:
                    return TestStatus.PASSED_LATE
                return TestStatus.PASSED_ON_TIME
            if result.passed is False:
                return TestStatus.FAILED
            # Attended but no pass-or-fail recorded yet: awaiting a grade.
            # A recorded score without a pass/fail is still awaiting a grade.
            return TestStatus.REGISTERED_NOT_GRADED
        if registration:
            # Registered but nothing recorded yet: awaiting a grade — never
            # failed, and never overdue even after the due date has passed.
            return TestStatus.REGISTERED_NOT_GRADED
        if due_date is None or now < due_date:
            return TestStatus.NOT_YET_DUE
        return TestStatus.OVERDUE

    def get_unit_progress_for_user(self, user_id: int) -> list[UnitInfo]:
        """Return UnitInfo list for a participant."""
        now = datetime.now(tz=BERLIN_TZ)

        # Get enrollments and their runs
        # Demo-run enrollments never contribute to a participant's progress:
        # they are excluded from the schedule (due dates) entirely.
        enrollments = (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user_id,
                CourseRun.course_id == self.course.id,
                CourseRun.status != "demo",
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
                CourseRun.status != "demo",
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

        # Build test registrations and results. Registrations made on a Demo
        # run's test dates are excluded: a Demo-run enrollment never
        # contributes to a participant's figures.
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
            if user.is_staff:
                continue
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
            failed_tests = sum(1 for ti in test_infos if ti.status == TestStatus.FAILED)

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
                )
            )

        return participants

    def _user_test_metrics(self, user_id: int) -> dict:
        """Per-user test figures over the user's whole history in the course.

        Every figure is derived from registrations and results that already
        exist. Demo-run registrations and results never contribute: a
        Demo-run enrollment never counts toward any figure shown on a run's
        overview.
        """
        now = datetime.now(tz=BERLIN_TZ)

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

        total_failed_sittings = 0
        failed_by_test: dict[int, int] = {}
        passed_test_ids: set[int] = set()
        last_attended_date: date | None = None
        registered_ahead = False

        for reg in registrations:
            if _as_berlin(reg.test_date.scheduled_at) > now:
                registered_ahead = True
            result = reg.result
            if result is None or not result.attended:
                continue
            # Attendance is authoritative: an unattended sitting is neither a
            # pass nor a fail, and only an attended, recorded pass clears a
            # test.
            attended_day = _as_berlin(reg.test_date.scheduled_at).date()
            if last_attended_date is None or attended_day > last_attended_date:
                last_attended_date = attended_day
            if result.passed is True:
                passed_test_ids.add(reg.test_id)
            elif result.passed is False:
                total_failed_sittings += 1
                failed_by_test[reg.test_id] = failed_by_test.get(reg.test_id, 0) + 1

        # Next test: the lowest-numbered test with no recorded passing result.
        next_test: Test | None = None
        for test in self.course.tests:  # already ordered by running_number
            if test.id not in passed_test_ids:
                next_test = test
                break

        days_since_last_attended: int | None = None
        if last_attended_date is not None:
            days_since_last_attended = (now.date() - last_attended_date).days

        open_failures: int | None = None
        if next_test is not None:
            open_failures = failed_by_test.get(next_test.id, 0)

        return {
            "total_failed_sittings": total_failed_sittings,
            "open_failures": open_failures,
            "days_since_last_attended": days_since_last_attended,
            "registered_ahead": registered_ahead,
            "next_test": next_test,
        }

    def get_next_test_summary(self, participants: list[RunParticipantInfo]) -> list[dict]:
        """Per-test up-next counts for a run's participants.

        For each course test in order: how many of the run's participants have
        that test as their next test, and how many of those have already failed
        it at least once (a second-or-later try). Participants who have passed
        every test contribute to no test's count.
        """
        summary = []
        for test in self.course.tests:  # already ordered by running_number
            up_next = 0
            second_plus = 0
            for p in participants:
                if p.next_test is not None and p.next_test.id == test.id:
                    up_next += 1
                    if p.open_failures is not None and p.open_failures > 0:
                        second_plus += 1
            summary.append({"test": test, "up_next": up_next, "second_plus": second_plus})
        return summary

    def get_run_overview(self, course_run: CourseRun) -> list[RunParticipantInfo]:
        """Return per-participant overview figures scoped to one run's roster.

        Progress figures are computed exactly as for the course-wide overview
        (they are a function of the participant's own enrollments, pace and
        records); only the roster is scoped to the given run's enrollments.
        """
        from app.models import CourseUser

        enrollments = (
            self.db.query(CourseRunEnrollment)
            .filter(CourseRunEnrollment.course_run_id == course_run.id)
            .order_by(CourseRunEnrollment.enrolled_at)
            .all()
        )

        # A Demo run's own roster is excluded from the overview: every
        # enrollment made in a Demo run is kept out of any list or count
        # shown on a run's overview.
        if course_run.status == "demo":
            return []

        participants = []
        for enrollment in enrollments:
            user = enrollment.user
            if user.is_staff:
                continue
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

            # Test figures over the participant's whole history in the course:
            # total failed sittings, open failures on their next test, days
            # since their last attended test and whether any registration is
            # still ahead of them. The next test itself is still needed for
            # the open-failures figure and the next-test summary below.
            metrics = self._user_test_metrics(user.id)

            cu = (
                self.db.query(CourseUser)
                .filter(CourseUser.user_id == user.id, CourseUser.course_id == self.course.id)
                .first()
            )
            pace = cu.pace if cu else "normal"

            # Number of (non-Demo) course runs this participant is enrolled
            # in. Demo enrollments are excluded so this reads the same on
            # every run's overview and is unaffected by Demo-run enrollments.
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

            participants.append(
                RunParticipantInfo(
                    user_id=user.id,
                    username=user.username,
                    email=user.email,
                    full_name=user.full_name,
                    pace=pace,
                    status=status,
                    completed_units=completed_units,
                    total_units=len(unit_infos),
                    passed_tests=passed_tests,
                    total_tests=len(test_infos),
                    course_run_count=course_run_count,
                    total_failed_sittings=metrics["total_failed_sittings"],
                    open_failures=metrics["open_failures"],
                    days_since_last_attended=metrics["days_since_last_attended"],
                    registered_ahead=metrics["registered_ahead"],
                    next_test=metrics["next_test"],
                )
            )

        return participants

    def get_participant_detail(self, user_id: int) -> ParticipantDetail | None:
        """Everything the instructor's per-participant detail page shows.

        Figures are computed exactly as for one row of a run's overview, so the
        page matches what the overview shows for the same participant.
        Returns None when the user is not a participant of this course.
        """
        from app.models import CourseUser

        cu = (
            self.db.query(CourseUser)
            .filter(CourseUser.user_id == user_id, CourseUser.course_id == self.course.id)
            .first()
        )
        if not cu or not cu.is_participant or cu.user.is_staff:
            return None

        user = cu.user
        unit_infos = self.get_unit_progress_for_user(user_id)
        test_infos = self.get_test_progress_for_user(user_id)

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

        metrics = self._user_test_metrics(user_id)

        course_run_count = (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user_id,
                CourseRun.course_id == self.course.id,
                CourseRun.status != "demo",
            )
            .count()
        )

        runs = (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user_id,
                CourseRun.course_id == self.course.id,
                CourseRun.status != "demo",
            )
            .options(selectinload(CourseRunEnrollment.course_run))
            .order_by(CourseRunEnrollment.sequence)
            .all()
        )

        finished_units = [
            ui for ui in unit_infos if ui.progress and ui.progress.finished_at
        ]
        in_progress_units = [
            ui
            for ui in unit_infos
            if ui.progress and ui.progress.started_at and not ui.progress.finished_at
        ]

        # Every registration over the participant's whole history in the course,
        # one row per registration, with its recorded result if one exists.
        # Demo-run registrations never contribute, consistent with every other
        # figure on this page and on a run's overview.
        sittings = (
            self.db.query(TestRegistration)
            .filter(TestRegistration.user_id == user_id)
            .join(TestRegistration.test)
            .filter(Test.course_id == self.course.id)
            .join(TestRegistration.test_date)
            .join(TestDate.course_run)
            .filter(CourseRun.status != "demo")
            .options(
                selectinload(TestRegistration.test),
                selectinload(TestRegistration.test_date),
                selectinload(TestRegistration.result),
            )
            .order_by(Test.running_number, TestDate.scheduled_at)
            .all()
        )

        return ParticipantDetail(
            user_id=user.id,
            username=user.username,
            email=user.email,
            pace=cu.pace,
            status=status,
            completed_units=completed_units,
            total_units=len(unit_infos),
            passed_tests=passed_tests,
            total_tests=len(test_infos),
            course_run_count=course_run_count,
            total_failed_sittings=metrics["total_failed_sittings"],
            open_failures=metrics["open_failures"],
            days_since_last_attended=metrics["days_since_last_attended"],
            registered_ahead=metrics["registered_ahead"],
            next_test=metrics["next_test"],
            runs=runs,
            finished_units=finished_units,
            in_progress_units=in_progress_units,
            sittings=sittings,
        )
