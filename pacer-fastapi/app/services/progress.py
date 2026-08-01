from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, asdict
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
            "pending_grade": "status-grey",
            "passed_on_time": "status-passed",
            "passed_late": "status-passed",
            "failed": "status-red",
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
    next_unit: Unit | None = None
    next_test: Test | None = None
    course_runs_count: int = 1
    total_test_failures: int = 0
    open_failures: int = 0
    days_since_last_attended: int | None = None
    has_registered_ahead: bool = False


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
        # Attended and graded as passing
        if result and result.attended and result.passed is True:
            if due_date and registration and registration.test_date.scheduled_at > due_date:
                return TestStatus.PASSED_LATE
            return TestStatus.PASSED_ON_TIME

        # Attended and graded as failing
        if result and result.attended and result.passed is False:
            return TestStatus.FAILED

        # Attended or registered but not yet graded (no pass/fail recorded)
        if (result and result.attended and result.passed is None) or (registration and not result):
            return TestStatus.PENDING_GRADE

        # Never registered or absent (result.attended=False)
        # Due date in future or no due date: NOT_YET_DUE
        # Due date in past: OVERDUE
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

    def _get_total_test_failures(self, user_id: int) -> int:
        """Get total number of failed sittings across all tests in the course."""
        results = (
            self.db.query(TestResult)
            .join(TestResult.test_registration)
            .join(TestRegistration.test)
            .filter(
                TestResult.user_id == user_id if hasattr(TestResult, 'user_id') else TestRegistration.user_id == user_id,
                Test.course_id == self.course.id,
                TestResult.attended == True,
                TestResult.passed == False,
            )
            .all()
        )
        return len(results)

    def _get_total_test_failures_corrected(self, user_id: int) -> int:
        """Get total number of failed sittings across all tests in the course.
        A failed sitting = attended the test and was graded as failing.
        """
        registrations = (
            self.db.query(TestRegistration)
            .join(TestRegistration.test)
            .filter(
                TestRegistration.user_id == user_id,
                Test.course_id == self.course.id,
            )
            .all()
        )

        count = 0
        for reg in registrations:
            if reg.result and reg.result.attended and reg.result.passed is False:
                count += 1
        return count

    def _get_open_failures(self, user_id: int, next_test: Test | None) -> int:
        """Get number of failed sittings of the user's next test."""
        if not next_test:
            return 0

        registrations = (
            self.db.query(TestRegistration)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == next_test.id,
            )
            .all()
        )

        count = 0
        for reg in registrations:
            if reg.result and reg.result.attended and reg.result.passed is False:
                count += 1
        return count

    def _get_days_since_last_attended(self, user_id: int) -> int | None:
        """Get number of whole days since the most recent test they attended."""
        registrations = (
            self.db.query(TestRegistration)
            .filter(TestRegistration.user_id == user_id)
            .join(TestRegistration.test)
            .filter(Test.course_id == self.course.id)
            .all()
        )

        last_attended_at = None
        for reg in registrations:
            if reg.result and reg.result.attended:
                if last_attended_at is None or reg.test_date.scheduled_at > last_attended_at:
                    last_attended_at = reg.test_date.scheduled_at

        if last_attended_at is None:
            return None

        now = datetime.now(tz=BERLIN_TZ)
        delta = now - last_attended_at
        return delta.days

    def _get_has_registered_ahead(self, user_id: int, course_run_id: int) -> bool:
        """Check if user has any test registered for a date still in the future."""
        now = datetime.now(tz=BERLIN_TZ)

        registrations = (
            self.db.query(TestRegistration)
            .join(TestRegistration.test_date)
            .filter(
                TestRegistration.user_id == user_id,
                TestDate.course_run_id == course_run_id,
                TestDate.scheduled_at > now,
            )
            .all()
        )

        return len(registrations) > 0

    def _get_next_test_correct(self, user_id: int) -> Test | None:
        """Get the next test: lowest-numbered test with no recorded passing result.
        A test has a passing result if at least one registration for it is attended and passed=True.
        """
        tests = (
            self.db.query(Test)
            .filter(Test.course_id == self.course.id)
            .order_by(Test.running_number)
            .all()
        )

        for test in tests:
            # Check if this test has a passing result from any registration
            has_passing = False
            registrations = (
                self.db.query(TestRegistration)
                .filter(TestRegistration.user_id == user_id, TestRegistration.test_id == test.id)
                .all()
            )

            for reg in registrations:
                if reg.result and reg.result.attended and reg.result.passed is True:
                    has_passing = True
                    break

            if not has_passing:
                return test

        return None

    def get_participant_overview(self) -> list[ParticipantInfo]:
        """Return overview of all participants for instructor dashboard.
        Excludes staff-role users and enrollments in demo runs.
        """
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
            failed_tests = sum(
                1
                for ti in test_infos
                if ti.status == TestStatus.FAILED
            )

            next_unit = None
            for ui in unit_infos:
                if ui.status in (UnitStatus.NOT_YET_DUE, UnitStatus.NOT_STARTED, UnitStatus.IN_PROGRESS, UnitStatus.BEHIND):
                    next_unit = ui.unit
                    break

            next_test = None
            for ti in test_infos:
                if ti.status in (TestStatus.NOT_YET_DUE, TestStatus.OVERDUE, TestStatus.PENDING_GRADE):
                    next_test = ti.test
                    break

            if overdue_units >= 4 or overdue_tests >= 2:
                status = ParticipantStatus.RED
            elif overdue_units >= 2 or overdue_tests >= 1:
                status = ParticipantStatus.YELLOW
            else:
                status = ParticipantStatus.GREEN

            course_runs_count = (
                self.db.query(CourseRunEnrollment)
                .join(CourseRunEnrollment.course_run)
                .filter(
                    CourseRunEnrollment.user_id == user.id,
                    CourseRun.course_id == self.course.id,
                    CourseRun.status != "demo",
                )
                .distinct()
                .count()
            )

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
                    course_runs_count=course_runs_count,
                )
            )

        return participants

    def get_run_participant_overview(self, course_run_id: int) -> list[ParticipantInfo]:
        """Return overview of participants enrolled in a specific course run.
        Excludes staff-role users and enrollments in demo runs.
        """
        from app.models import CourseUser

        enrollments = (
            self.db.query(CourseRunEnrollment)
            .filter(CourseRunEnrollment.course_run_id == course_run_id)
            .all()
        )

        participants = []
        for enrollment in enrollments:
            user = enrollment.user

            if user.is_staff:
                continue

            cu = (
                self.db.query(CourseUser)
                .filter(CourseUser.user_id == user.id, CourseUser.course_id == self.course.id)
                .first()
            )
            pace = cu.pace if cu else "normal"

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
            failed_tests = sum(
                1
                for ti in test_infos
                if ti.status == TestStatus.FAILED
            )

            next_unit = None
            for ui in unit_infos:
                if ui.status in (UnitStatus.NOT_YET_DUE, UnitStatus.NOT_STARTED, UnitStatus.IN_PROGRESS, UnitStatus.BEHIND):
                    next_unit = ui.unit
                    break

            next_test = self._get_next_test_correct(user.id)

            if overdue_units >= 4 or overdue_tests >= 2:
                status = ParticipantStatus.RED
            elif overdue_units >= 2 or overdue_tests >= 1:
                status = ParticipantStatus.YELLOW
            else:
                status = ParticipantStatus.GREEN

            course_runs_count = (
                self.db.query(CourseRunEnrollment)
                .join(CourseRunEnrollment.course_run)
                .filter(
                    CourseRunEnrollment.user_id == user.id,
                    CourseRun.course_id == self.course.id,
                    CourseRun.status != "demo",
                )
                .distinct()
                .count()
            )

            total_test_failures = self._get_total_test_failures_corrected(user.id)
            open_failures = self._get_open_failures(user.id, next_test)
            days_since_last_attended = self._get_days_since_last_attended(user.id)
            has_registered_ahead = self._get_has_registered_ahead(user.id, course_run_id)

            participants.append(
                ParticipantInfo(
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
                    has_registered_ahead=has_registered_ahead,
                )
            )

        return participants

    def get_next_test_summary(self, course_run_id: int, participants: list[ParticipantInfo]) -> list[dict]:
        """Get summary of which test each participant has next and how many are on a retry.
        Returns a list of dicts with: test_id, test_number, test_title, up_next_count, second_or_later_try_count
        """
        summary = []

        for test in self.course.tests:
            up_next_count = 0
            second_or_later_try_count = 0

            for p in participants:
                if p.next_test and p.next_test.id == test.id:
                    up_next_count += 1
                    if p.open_failures > 0:
                        second_or_later_try_count += 1

            summary.append({
                'test_id': test.id,
                'test_number': test.running_number,
                'test_title': test.title,
                'up_next_count': up_next_count,
                'second_or_later_try_count': second_or_later_try_count,
            })

        return summary
