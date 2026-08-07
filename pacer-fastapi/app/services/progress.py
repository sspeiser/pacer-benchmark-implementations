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
    CourseUser,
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
TODAY_DATE = date.today()  # cached at module load time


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
    username: str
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
    # New fields for run overview
    total_test_failures: int = 0
    open_failures: int | None = None  # None means "no next test" (not a number)
    days_since_last_attended: int | None = None  # None means "never attended"
    has_registrations_ahead: bool = False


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

        # ---- Compute whole-history per-student metrics for run overview ----
        # Total failed sittings across all runs of this course.
        total_test_failures = self._count_total_failed_sitting(user.id)

        # Next test (for open failures and summary)
        next_test_obj = self._get_next_test_for_user(user.id)

        # Open failures: failed sittings of the participant's current next test
        if next_test_obj:
            open_failures = self._count_failed_sitting_of_test(user.id, next_test_obj.id)
        else:
            open_failures = None  # not a number — no next test

        # Days since last attended (across all runs of this course)
        last_attended_date = self._last_attended_date(user.id)
        if last_attended_date is None:
            days_since_last_attended = None
        else:
            days_since_last_attended = (TODAY_DATE - last_attended_date).days

        # Registered ahead: any registration for a date still in the future?
        has_registrations_ahead = self._has_upcoming_registration(user.id)

        if overdue_units >= 4 or overdue_tests >= 2:
            status = ParticipantStatus.RED
        elif overdue_units >= 2 or overdue_tests >= 1:
            status = ParticipantStatus.YELLOW
        else:
            status = ParticipantStatus.GREEN

        return ParticipantInfo(
            user_id=user.id,
            email=user.email,
            username=user.username,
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
            has_registrations_ahead=has_registrations_ahead,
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

    # ---- helper methods for run-overview metrics ----

    def _get_course_run_ids(self, user_id: int) -> set[int]:
        """Every non-demo course-run of this course the user has been enrolled in."""
        runs = (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user_id,
                CourseRun.course_id == self.course.id,
                CourseRun.status != "demo",
            )
            .all()
        )
        return {r.course_run_id for r in runs}

    def _get_course_tests(self) -> list[Test]:
        return (
            self.db.query(Test)
            .filter(Test.course_id == self.course.id)
            .order_by(Test.running_number)
            .all()
        )

    def _passed_test_ids(self, user_id: int) -> set[int]:
        """Ids of the course's tests the participant has a passing result for."""
        reg_ids = (
            self.db.query(TestRegistration.test_id)
            .join(TestRegistration.result)
            .filter(
                Test.course_id == self.course.id,
                TestRegistration.user_id == user_id,
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == True,
            )
            .all()
        )
        return {r[0] for r in reg_ids}

    def _get_next_test_for_user(self, user_id: int) -> Test | None:
        """Lowest-numbered test the participant has no passing result for, or None."""
        passed = self._passed_test_ids(user_id)
        for test in self._get_course_tests():
            if test.id not in passed:
                return test
        return None

    def _count_total_failed_sitting(self, user_id: int) -> int:
        """Total failed sittings across the participant's whole course history."""
        count = (
            self.db.query(TestResult)
            .join(TestRegistration)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test.has(Test.course_id == self.course.id),
                TestRegistration.test_date.has(
                    TestDate.course_run.has(CourseRun.status != "demo")
                ),
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == False,
            )
            .count()
        )
        return count

    def _count_failed_sitting_of_test(self, user_id: int, test_id: int) -> int:
        """Failed sittings of a particular test across the participant's whole course history."""
        count = (
            self.db.query(TestResult)
            .join(TestRegistration)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == test_id,
                TestRegistration.test_date.has(
                    TestDate.course_run.has(CourseRun.status != "demo")
                ),
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == False,
            )
            .count()
        )
        return count

    def _last_attended_date(self, user_id: int) -> date | None:
        """Latest attended-test date across the course's runs, or None."""
        row = (
            self.db.query(TestRegistration.id, TestDate.scheduled_at)
            .join(TestResult, TestRegistration.result)
            .join(TestDate, TestRegistration.test_date)
            .join(Test, TestRegistration.test)
            .join(CourseRun, TestDate.course_run)
            .filter(
                TestRegistration.user_id == user_id,
                Test.course_id == self.course.id,
                CourseRun.status != "demo",
                TestResult.attended == True,  # noqa: E712
            )
            .order_by(TestDate.scheduled_at.desc())
            .first()
        )
        if row is None:
            return None
        sched = row[1]
        return sched.date() if hasattr(sched, 'date') else sched

    def _has_upcoming_registration(self, user_id: int) -> bool:
        """Whether the participant has any test registration for a future date."""
        row = (
            self.db.query(TestRegistration.id)
            .join(TestDate)
            .join(TestDate.course_run)
            .filter(
                TestRegistration.user_id == user_id,
                TestDate.course_run.has(CourseRun.status != "demo"),
                TestDate.scheduled_at > datetime.now(tz=BERLIN_TZ),
            )
            .first()
        )
        return row is not None

    # ---- next-test summary for run overview ----

    def get_run_next_test_summary(self, course_run: CourseRun) -> list[dict]:
        """Return a list of dicts for the next-test distribution of this run's participants.

        Each dict has keys: test (Test), up_next (int), second_or_later (int).
        Every test of the course is listed, in running_num order.
        """
        tests = self._get_course_tests()

        # Enrollments for this run (excluding staff)
        enrollments = (
            self.db.query(CourseRunEnrollment)
            .filter(CourseRunEnrollment.course_run_id == course_run.id)
            .all()
        )
        enrolled_user_ids = {e.user_id for e in enrollments}

        summary: list[dict] = []
        for test in tests:
            up_next = 0
            second_or_later = 0
            for uid in enrolled_user_ids:
                # Is this test the participant's next (lowest unpassed) test?
                passed = self._passed_test_ids(uid)
                if test.id in passed:
                    continue
                # It is their next only if no earlier test is also unpassed
                is_next = True
                for candidate in tests:
                    if candidate.running_number < test.running_number and candidate.id not in passed:
                        is_next = False
                        break
                if not is_next:
                    continue
                up_next += 1
                # Has this user failed this test before?
                failed_count = self._count_failed_sitting_of_test(uid, test.id)
                # Only count second-or-later for users who have already been enrolled here,
                # we only need to exclude the case where the failed attempt is also from this run?
                # Actually — "at least one failed sitting" across ALL their runs.
                if failed_count >= 1:
                    second_or_later += 1
            summary.append({
                "test": test,
                "up_next": up_next,
                "second_or_later": second_or_later,
            })
        return summary


# ======================================================================
# Student detail page data collection (helper)
# ======================================================================

class _TestSittingInfo:
    """Holds a test sitting's display values for the template."""
    __slots__ = ['test', 'scheduled_at', 'attended', 'percentage', 'passed', 'note', 'no_result']
    
    def __init__(self, test, scheduled_at, attended=None, percentage=None, passed=None, note='', no_result=False):
        self.test = test
        self.scheduled_at = scheduled_at
        self.attended = attended
        self.percentage = percentage
        self.passed = passed
        self.note = note if note is not None else ''
        self.no_result = no_result


def _build_student_detail_data(db: Session, course: Course, user_id: int) -> dict:
    """Gather all data needed for the student detail page.

    Returns a dict with keys that map directly to template variables.
    All computation happens across the student's whole history in this course.
    """
    calc = ProgressCalculator(db, course)

    # ---- Course runs the student is enrolled in (all non-demo runs of this course) ----
    enrollments_rows = (
        db.query(CourseRunEnrollment, CourseRun)
        .join(CourseRunEnrollment.course_run)
        .filter(
            CourseRunEnrollment.user_id == user_id,
            CourseRun.status != "demo",
        )
        .order_by(CourseRunEnrollment.sequence)
        .all()
    )
    course_runs_list = []
    for enr, run in enrollments_rows:
        course_runs_list.append({
            'title': run.title,
            'start_date': run.start_date,
            'end_date': run.end_date,
            'status': run.status,
            'sequence': enr.sequence,
        })

    # ---- Pace from CourseUser ----
    cu_record = (
        db.query(CourseUser).filter(
            CourseUser.user_id == user_id,
            CourseUser.course_id == course.id,
        ).first()
    )
    pace = cu_record.pace if cu_record else "normal"

    # ---- Unit progress: all units the student has touched, with finish dates ----
    unit_ids_in_course = [u.id for u in course.units]
    if unit_ids_in_course:
        progress_records = (
            db.query(UnitProgress).filter(
                UnitProgress.user_id == user_id,
                UnitProgress.unit_id.in_(unit_ids_in_course),
            ).all()
        )
    else:
        progress_records = []

    # Build unit_progress_list with raw finish_at for finished / in-progress distinction
    unit_progress_list = []
    for prog in progress_records:
        matching_unit = None
        for u in course.units:
            if u.id == prog.unit_id:
                matching_unit = u
                break
        if matching_unit is not None and prog.user_id == user_id:
            unit_progress_list.append({
                'unit': matching_unit,
                'finished_at': prog.finished_at,  # None means started but not finished
            })

    # ---- Test history: all non-demo test sittings for this student ----
    reg_rows = (
        db.query(TestRegistration, TestDate, Test, TestResult)
        .join(TestRegistration.test_date)
        .join(TestRegistration.test)
        .outerjoin(TestRegistration.result)
        .filter(
            TestRegistration.user_id == user_id,
            Test.course_id == course.id,
        )
        .order_by(TestRegistration.registered_at)
        .all()
    )
    test_sittings_list = []
    for reg, td, test, result in reg_rows:
        if td.course_run.status == "demo":
            continue
        if result is None:
            test_sittings_list.append(_TestSittingInfo(
                test=test, scheduled_at=td.scheduled_at, no_result=True,
            ))
        else:
            pct = round(result.percentage) if result.percentage is not None else None
            test_sittings_list.append(_TestSittingInfo(
                test=test,
                scheduled_at=td.scheduled_at,
                attended=result.attended,
                percentage=pct,
                passed=result.passed,
                note=result.notes or '',
                no_result=False,
            ))

    # ---- Statistics (reuse ProgressCalculator helpers) ----
    unit_infos = calc.get_unit_progress_for_user(user_id)
    test_infos = calc.get_test_progress_for_user(user_id)

    completed_units = sum(
        1 for ui in unit_infos if ui.status in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE)
    )
    total_units = len(unit_infos)
    passed_tests = sum(
        1 for ti in test_infos if ti.status in (TestStatus.PASSED_ON_TIME, TestStatus.PASSED_LATE)
    )
    total_tests_count = len(test_infos)

    total_test_failures = calc._count_total_failed_sitting(user_id)
    next_test_obj = calc._get_next_test_for_user(user_id)
    next_test_title = next_test_obj.title if next_test_obj else None

    open_failures = calc._count_failed_sitting_of_test(user_id, next_test_obj.id) if next_test_obj is not None else None

    last_attended_date = calc._last_attended_date(user_id)
    if last_attended_date is None:
        days_since_last_attended = None
    else:
        days_since_last_attended = (TODAY_DATE - last_attended_date).days

    has_registrations_ahead = calc._has_upcoming_registration(user_id)

    overdue_units = sum(
        1 for ui in unit_infos if ui.status in (UnitStatus.NOT_STARTED, UnitStatus.BEHIND)
    )
    overdue_tests_count = sum(1 for ti in test_infos if ti.status == TestStatus.OVERDUE)

    if overdue_units >= 4 or overdue_tests_count >= 2:
        status_value = "red"
        status_label = "At risk"
    elif overdue_units >= 2 or overdue_tests_count >= 1:
        status_value = "yellow"
        status_label = "Behind"
    else:
        status_value = "green"
        status_label = "On track"

    return {
        'pace': pace,
        'status_value': status_value,
        'status_label': status_label,
        'course_run_count': len(course_runs_list),
        'completed_units': completed_units,
        'total_units': total_units,
        'passed_tests': passed_tests,
        'total_tests': total_tests_count,
        'total_test_failures': total_test_failures,
        'open_failures': open_failures,
        'days_since_last_attended': days_since_last_attended,
        'has_registrations_ahead': has_registrations_ahead,
        'next_test_title': next_test_title,
        'course_runs': course_runs_list,
        'unit_progress_raw': unit_progress_list,
        'test_sittings': test_sittings_list,
    }
