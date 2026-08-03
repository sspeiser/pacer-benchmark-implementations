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
    ON_TRACK = "on_track"
    BEHIND = "behind"
    AT_RISK = "at_risk"

    @property
    def label(self) -> str:
        return {
            "on_track": "On track",
            "behind": "Behind",
            "at_risk": "At risk",
        }[self.value]

    @property
    def css_class(self) -> str:
        return {
            "on_track": "status-green",
            "behind": "status-yellow",
            "at_risk": "status-red",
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
    username: str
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
    total_test_failures: int = 0
    open_failures: int | None = None
    days_since_last_attended: int | None = None
    registered_ahead: bool = False
    course_runs_count: int = 0
    next_unit: str | None = None
    next_test: str | None = None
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
        # 1. Attended and graded as fail or pass
        if result and result.attended:
            if result.passed is True:
                if due_date and registration and registration.test_date.scheduled_at > due_date:
                    return TestStatus.PASSED_LATE
                return TestStatus.PASSED_ON_TIME
            elif result.passed is False:
                return TestStatus.FAILED

        # 2. Awaiting grade (Registered or Attended, but not yet graded as pass/fail)
        # Note: an absence (result.attended == False) takes precedence over awaiting a grade per req 2.
        if (registration or (result and result.attended)) and (not result or result.passed is None):
            # If they are recorded as absent, it's not "awaiting grade", it's treated as not taken.
            if result and not result.attended:
                pass # Fall through to overdue/not-yet-due logic
            else:
                return TestStatus.REGISTERED_NOT_GRADED

        # 3. Not yet due or Overdue (Never registered, Absent, or’Not taken’)
        if due_date is None or now < due_date:
            return TestStatus.NOT_YET_DUE
        return TestStatus.OVERDUE

    def get_next_test_summary(self, participants: list[ParticipantInfo]) -> list[dict]:
        """
        Return a summary of next tests for the given participants.
        Each test in the course should have an entry.
        """
        tests = self.course.tests  # already ordered by running_number
        summary = []

        for test in tests:
            up_next = 0
            second_plus_try = 0

            for p in participants:
                if p.next_test_id == test.id:
                    up_next += 1
                    # "2nd+ try" means they have at least one failed sitting of this test
                    # We can use the total failures for this specific test.
                    # Since we are already in a loop, it might be better to calculate these counts more efficiently.
                    # But let's start with simple logic first.
                    if self._count_failed_sittings(p.user_id, test.id) > 0:
                        second_plus_try += 1

            summary.append({
                "test": test,
                "up_next": up_next,
                "second_plus_try": second_plus_try,
            })

        return summary

    def _count_failed_sittings(self, user_id: int, test_id: int) -> int:
        """Count failed sittings for a user and test across all runs."""
        return (
            self.db.query(TestResult)
            .join(TestRegistration)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == test_id,
                TestResult.attended == True,
                TestResult.passed == False,
            )
            .count()
        )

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

    def get_test_progress_for_user(self, user_id: int, exclude_demo: bool = True) -> list[TestInfo]:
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

        if exclude_demo:
            # Filter out registrations from demo runs
            filtered_regs = []
            for reg in registrations:
                # A registration is tied to a TestDate, which is tied to a CourseRun
                run = reg.test_date.course_run
                if run.status != "demo":
                    filtered_regs.append(reg)
            registrations = filtered_regs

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

        return self._calculate_overview_for_users(course_users)


    def get_participant_overview_for_run(self, course_run: CourseRun) -> list[ParticipantInfo]:
        """Return overview of participants enrolled in a specific run."""
        enrollments = (
            self.db.query(CourseRunEnrollment)
            .filter(CourseRunEnrollment.course_run_id == course_run.id)
            .all()
        )

        # Need CourseUser objects for the calculator to get pace etc.
        from app.models import CourseUser
        user_ids = [e.user_id for e in enrollments]
        course_users = (
            self.db.query(CourseUser)
            .filter(
                CourseUser.course_id == self.course.id,
                CourseUser.user_id.in_(user_ids),
            )
            .all()
        )

        return self._calculate_overview_for_users(course_users)


    def get_next_not_yet_passed_test(self, user_id: int) -> Test | None:
        """Return the lowest-numbered test for which the user has no recorded passing result."""
        tests = self.course.tests  # already ordered by running_number
        for test in tests:
            # A passing result is one where the participant attended and was graded as having passed.
            has_passed = (
                self.db.query(TestResult)
                .join(TestRegistration)
                .filter(
                    TestRegistration.user_id == user_id,
                    TestRegistration.test_id == test.id,
                    TestResult.attended == True,
                    TestResult.passed == True,
                )
                .first()
            )
            if not has_passed:
                return test
        return None

    def _calculate_overview_for_users(self, course_users: list[CourseUser]) -> list[ParticipantInfo]:
        participants = []
        now = datetime.now(tz=BERLIN_TZ)
        today = date.today()

        for cu in course_users:
            user = cu.user
            if user.is_staff:
                continue

            unit_infos = self.get_unit_progress_for_user(user.id)
            test_infos = self.get_test_progress_for_user(user.id, exclude_demo=True)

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
                status = ParticipantStatus.AT_RISK
            elif overdue_units >= 2 or overdue_tests >= 1:
                status = ParticipantStatus.BEHIND
            else:
                status = ParticipantStatus.ON_TRACK

            # Next unit and test
            next_unit = next((ui.unit.title for ui in unit_infos if ui.status not in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE)), None)

            next_test_obj = self.get_next_not_yet_passed_test(user.id)
            next_test_title = next_test_obj.title if next_test_obj else None
            next_test_id = next_test_obj.id if next_test_obj else None

            # Total test failures (whole history, all runs)
            total_failures = (
                self.db.query(TestResult)
                .join(TestRegistration)
                .filter(
                    TestRegistration.user_id == user.id,
                    TestResult.attended == True,
                    TestResult.passed == False,
                )
                .count()
            )

            # Open failures (of next test)
            open_failures = None
            if next_test_obj:
                open_failures = (
                    self.db.query(TestResult)
                    .join(TestRegistration)
                    .filter(
                        TestRegistration.user_id == user.id,
                        TestRegistration.test_id == next_test_id,
                        TestResult.attended == True,
                        TestResult.passed == False,
                    )
                    .count()
                )

            # Days since last attended
            last_result = (
                self.db.query(TestResult)
                .join(TestRegistration)
                .filter(
                    TestRegistration.user_id == user.id,
                    TestResult.attended == True,
                )
                .order_by(TestResult.recorded_at.desc())
                .first()
            )
            days_since = None
            if last_result:
                # recorded_at is UTC datetime. Use .date() for whole days comparison.
                last_attended_date = last_result.recorded_at.date()
                days_since = (today - last_attended_date).days

            # Registered ahead (future registration)
            registered_ahead = (
                self.db.query(TestRegistration)
                .join(TestDate)
                .filter(
                    TestRegistration.user_id == user.id,
                    TestDate.scheduled_at > now,
                )
                .first()
            ) is not None

            # Count all runs the user is enrolled in (including demo)
            runs_count = (
                self.db.query(CourseRunEnrollment)
                .join(CourseRunEnrollment.course_run)
                .filter(
                    CourseRunEnrollment.user_id == user.id,
                    CourseRun.course_id == self.course.id,
                )
                .count()
            )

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
                    total_test_failures=total_failures,
                    open_failures=open_failures,
                    days_since_last_attended=days_since,
                    registered_ahead=registered_ahead,
                    course_runs_count=runs_count,
                    next_unit=next_unit,
                    next_test=next_test_title,
                    next_test_id=next_test_id,
                )
            )

        return participants

    def get_student_detail_data(self, user_id: int) -> dict | None:
        """Gather all information for a student's detail page across their whole history."""
        from app.models import CourseUser, CourseRunEnrollment, TestRegistration

        # 1. Statistics (via ParticipantInfo)
        cu = self.db.query(CourseUser).filter(
            CourseUser.user_id == user_id, CourseUser.course_id == self.course.id
        ).first()
        if not cu:
            return None

        # Use the existing overview calculation for a single user
        stats = self._calculate_overview_for_users([cu])[0]

        # 2. Course Runs
        runs_info = (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user_id,
                CourseRunEnrollment.course_run.course_id == self.course.id,
            )
            .order_by(CourseRunEnrollment.sequence)
            .all()
        )

        # 3. Unit Progress
        units = self.get_unit_progress_for_user(user_id)

        # 4. Test History
        test_history = (
            self.db.query(TestRegistration)
            .join(TestRegistration.test)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test.course_id == self.course.id,
            )
            .order_by(TestRegistration.registered_at)
            .all()
        )

        return {
            "stats": stats,
            "runs": runs_info,
            "units": units,
            "tests": test_history,
            "user": cu.user,
            "pace": cu.pace,
        }

