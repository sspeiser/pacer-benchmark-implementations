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
    PENDING_GRADE = "pending_grade"
    PASSED_ON_TIME = "passed_on_time"
    PASSED_LATE = "passed_late"
    FAILED = "failed"

    @property
    def css_class(self) -> str:
        return {
            "not_yet_due": "status-grey",
            "overdue": "status-red",
            "registered_not_graded": "status-registered",
            "pending_grade": "status-pending",
            "passed_on_time": "status-passed",
            "passed_late": "status-passed",
            "failed": "status-red",
        }[self.value]

    @property
    def label(self) -> str:
        return {
            "not_yet_due": "Not yet due",
            "overdue": "Overdue",
            "registered_not_graded": "Registered",
            "pending_grade": "Pending grade",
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
    course_runs_count: int = 1
    # New per-student metrics (run overview)
    total_test_failures: int = 0
    open_failures: int | None = None
    days_since_last_attended: int | None = None
    registered_ahead: bool = False
    next_test_id: int | None = None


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
        # Attended and pass/fail recorded
        if result and result.attended:
            if result.passed is True:
                # Passed — distinguish on-time vs late
                if due_date and registration and registration.test_date.scheduled_at > due_date:
                    return TestStatus.PASSED_LATE
                return TestStatus.PASSED_ON_TIME
            if result.passed is False:
                # Failed — only when attended AND explicitly graded as fail
                return TestStatus.FAILED
            # Attended but no pass/fail decision recorded (passed is None)
            # A recorded score alone does not count; pending a grade
            return TestStatus.PENDING_GRADE

        # Has result but student was NOT attended — treat as "not taken"
        # Attendance is authoritative: a graded outcome without attendance
        # is a data-quality signal, report as unattempted
        if result and not result.attended:
            if due_date is None or now < due_date:
                return TestStatus.NOT_YET_DUE
            return TestStatus.OVERDUE

        # Registered but no result recorded at all → pending grade
        if registration:
            return TestStatus.PENDING_GRADE

        # Never registered — original logic unchanged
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
        """Return TestInfo list for a participant.

        Test registrations are looked up across ALL runs of the course (not just
        currently enrolled ones) so that cross-run progress is preserved when a
        participant is moved from one run to another.  For each test running_number
        we keep the best registration (passed > failed > most recent).
        """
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

        # Collect ALL test registrations for this user across ALL runs of the
        # course (not just enrolled runs).  This ensures that when a participant
        # is moved from one run to another their historical results are still
        # visible and count toward progress.
        all_test_ids = [t.id for t in self.course.tests] if self.course.tests else []

        # Get test date IDs across all course runs (not just enrolled ones)
        all_test_date_ids: list[int] = []
        if all_test_ids:
            all_test_date_ids = (
                self.db.query(TestDate.id)
                .join(TestDate.test)
                .filter(
                    TestDate.course_run_id.in_(
                        self.db.query(CourseRun.id).filter(CourseRun.course_id == self.course.id)
                    ),
                    TestDate.test_id.in_(all_test_ids),
                )
                .with_entities(TestDate.id)
                .all()
            )
            all_test_date_ids = [td[0] for td in all_test_date_ids]

        registrations = (
            self.db.query(TestRegistration)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id.in_(all_test_ids),
            )
            .all()
        )

        # Available test dates per test (only for enrolled runs)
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

        # Group registrations by test id and keep the best one:
        # passed > failed > most recent registration.
        reg_by_test: dict[int, TestRegistration] = {}
        regs_by_test_id: dict[int, list[TestRegistration]] = {}
        for reg in registrations:
            regs_by_test_id.setdefault(reg.test_id, []).append(reg)

        for test_id, reg_list in regs_by_test_id.items():
            # Prefer any registration with a passed result
            passed_regs = [
                r for r in reg_list
                if r.result and r.result.passed
            ]
            if passed_regs:
                reg_by_test[test_id] = max(passed_regs, key=lambda r: r.registered_at)
            else:
                # Prefer any registration with a failed result
                failed_regs = [
                    r for r in reg_list
                    if r.result and r.result.passed is False  # noqa: E712
                ]
                if failed_regs:
                    reg_by_test[test_id] = max(failed_regs, key=lambda r: r.registered_at)
                else:
                    # Fall back to most recent registration
                    reg_by_test[test_id] = max(reg_list, key=lambda r: r.registered_at)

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

    def _count_course_runs(self, user_id: int) -> int:
        """Count non-demo runs this user is enrolled in for this course."""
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

    def _all_course_test_ids(self) -> list[int]:
        """Return all test ids for this course."""
        return [t.id for t in self.course.tests] if self.course.tests else []

    def _all_course_test_date_ids(self) -> list[int]:
        """Return all test date ids across ALL runs of this course.

        Does NOT filter by TestDate.test_id — that field may be NULL for some dates.
        Registrations carry their own test_id, so filtering happens there.
        """
        run_ids = (
            self.db.query(CourseRun.id)
            .filter(CourseRun.course_id == self.course.id)
            .with_entities(CourseRun.id)
            .all()
        )
        run_ids = [r[0] for r in run_ids]
        if not run_ids:
            return []

        ids = (
            self.db.query(TestDate.id)
            .filter(TestDate.course_run_id.in_(run_ids))
            .with_entities(TestDate.id)
            .all()
        )
        return [i[0] for i in ids]

    def _total_failed_sittings(self, user_id: int) -> int:
        """Count every attended+failed sitting across all tests and all runs."""
        all_test_ids = self._all_course_test_ids()
        if not all_test_ids:
            return 0
        test_date_ids = self._all_course_test_date_ids()
        if not test_date_ids:
            return 0

        count = (
            self.db.query(TestRegistration)
            .join(TestResult, TestResult.test_registration_id == TestRegistration.id)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id.in_(all_test_ids),
                TestRegistration.test_date_id.in_(test_date_ids),
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == False,  # noqa: E712
            )
            .count()
        )
        return count

    def _failed_sittings_of_test(self, user_id: int, test_id: int) -> int:
        """Count failed sittings of a specific test across all runs."""
        test_date_ids = self._all_course_test_date_ids()
        if not test_date_ids:
            return 0

        count = (
            self.db.query(TestRegistration)
            .join(TestResult, TestResult.test_registration_id == TestRegistration.id)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == test_id,
                TestRegistration.test_date_id.in_(test_date_ids),
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == False,  # noqa: E712
            )
            .count()
        )
        return count

    def _days_since_last_attended(self, user_id: int) -> int | None:
        """Return whole days since the most recent attended test, or None if never attended."""
        all_test_ids = self._all_course_test_ids()
        if not all_test_ids:
            return None
        test_date_ids = self._all_course_test_date_ids()
        if not test_date_ids:
            return None

        # Find the most recent attended registration
        latest = (
            self.db.query(TestRegistration)
            .join(TestResult, TestResult.test_registration_id == TestRegistration.id)
            .join(TestDate, TestDate.id == TestRegistration.test_date_id)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id.in_(all_test_ids),
                TestRegistration.test_date_id.in_(test_date_ids),
                TestResult.attended == True,  # noqa: E712
            )
            .order_by(TestDate.scheduled_at.desc())
            .first()
        )
        if not latest:
            return None

        last_attended = latest.test_date.scheduled_at.date()
        today = date.today()
        return (today - last_attended).days

    def _has_future_registration(self, user_id: int) -> bool:
        """Check if the user has any registration for a test date still in the future."""
        all_test_ids = self._all_course_test_ids()
        if not all_test_ids:
            return False

        now = datetime.now(tz=BERLIN_TZ)

        count = (
            self.db.query(TestRegistration)
            .join(TestDate, TestDate.id == TestRegistration.test_date_id)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id.in_(all_test_ids),
                TestDate.course_run_id.in_(
                    self.db.query(CourseRun.id).filter(CourseRun.course_id == self.course.id)
                ),
                TestDate.scheduled_at > now,
            )
            .count()
        )
        return count > 0

    def _next_test_id(self, user_id: int) -> int | None:
        """Return the id of the user's next test (lowest numbered not yet passed), or None."""
        passed_test_ids = {
            row[0] for row in self.db.query(TestRegistration.test_id)
            .join(TestResult, TestResult.test_registration_id == TestRegistration.id)
            .filter(
                TestRegistration.user_id == user_id,
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == True,  # noqa: E712
            )
            .all()
        }
        for test in self.course.tests:
            if test.id not in passed_test_ids:
                return test.id
        return None

    def _build_participant_info(
        self, user: User, pace: str, course_runs_count: int = 1
    ) -> ParticipantInfo:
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

        # New per-student metrics (whole-course history)
        total_test_failures = self._total_failed_sittings(user.id)
        next_test_id_val = self._next_test_id(user.id)
        if next_test_id_val is not None:
            open_failures = self._failed_sittings_of_test(user.id, next_test_id_val)
        else:
            open_failures = None
        days_since_last_attended = self._days_since_last_attended(user.id)
        registered_ahead = self._has_future_registration(user.id)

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
            course_runs_count=course_runs_count,
            total_test_failures=total_test_failures,
            open_failures=open_failures,
            days_since_last_attended=days_since_last_attended,
            registered_ahead=registered_ahead,
            next_test_id=next_test_id_val,
        )

    def get_participant_overview(self) -> list[ParticipantInfo]:
        """Return overview of all participants for instructor dashboard.

        Excludes staff-role users.
        """
        from app.models import CourseUser

        course_users = (
            self.db.query(CourseUser)
            .filter(
                CourseUser.course_id == self.course.id,
                CourseUser.is_participant == True,  # noqa: E712
            )
            .join(CourseUser.user)
            .filter(User.is_staff == False)  # noqa: E712
            .all()
        )

        result = []
        for cu in course_users:
            count = self._count_course_runs(cu.user_id)
            if count > 0:
                result.append(self._build_participant_info(cu.user, cu.pace, course_runs_count=count))
        return result

    def get_run_participant_overview(self, course_run: CourseRun) -> list[ParticipantInfo]:
        """Return an overview scoped to the participants enrolled in one run.

        Excludes staff-role users and demo-run enrollments (Requirement 6).
        The Course runs count reflects non-demo enrollments across all runs.
        """
        from app.models import CourseUser

        # Get only non-demo, non-staff enrollments for this run
        enrollments = (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.user)
            .filter(
                CourseRunEnrollment.course_run_id == course_run.id,
                User.is_staff == False,  # noqa: E712
            )
            .order_by(CourseRunEnrollment.enrolled_at)
            .all()
        )

        participants = []
        for enrollment in enrollments:
            user = enrollment.user
            cu = (
                self.db.query(CourseUser)
                .filter(
                    CourseUser.user_id == user.id,
                    CourseUser.course_id == self.course.id,
                )
                .first()
            )
            pace = cu.pace if cu else "normal"
            # Count non-demo runs this user is enrolled in
            count = self._count_course_runs(user.id)
            participants.append(self._build_participant_info(user, pace, course_runs_count=count))

        return participants

    def compute_next_test_summary(
        self, participants: list[ParticipantInfo]
    ) -> list[dict]:
        """Build a summary table: for each course test, how many participants have it next and how many are retrying.

        Returns a list of dicts with keys: test (Test), up_next (int), second_or_later (int).
        """
        # Count how many participants have each test as their next test
        up_next_count: dict[int, int] = {}
        for p in participants:
            if p.next_test_id is not None:
                up_next_count[p.next_test_id] = up_next_count.get(p.next_test_id, 0) + 1

        result = []
        for test in self.course.tests:
            count = up_next_count.get(test.id, 0)
            # Among those who have this test next, how many have at least one failed sitting?
            retry_count = 0
            if count > 0:
                for p in participants:
                    if p.next_test_id == test.id:
                        failed_of_this = self._failed_sittings_of_test(p.user_id, test.id)
                        if failed_of_this > 0:
                            retry_count += 1
            result.append({
                "test": test,
                "up_next": count,
                "second_or_later": retry_count,
            })
        return result
