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
            "pending_grade": "status-registered",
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
    course_runs_count: int = 0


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
        """
        Calculate the status of a single test registration.

        Rules (per spec):
        - Failed only when attended=True AND passed=False (explicitly graded as fail)
        - Absent (attended=False) is never failed: overdue if past due date, not yet due otherwise
        - No pass/fail recorded (passed=None) means awaiting grade, never overdue or failed
        """
        # No registration at all - purely deadline-based
        if registration is None:
            if due_date is None or now < due_date:
                return TestStatus.NOT_YET_DUE
            return TestStatus.OVERDUE

        # Has a result recorded
        if result is not None:
            # Attendance is authoritative: absence means test not taken
            if not result.attended:
                # Absent - never fail, just overdue/not yet due based on deadline
                if due_date is None or now < due_date:
                    return TestStatus.NOT_YET_DUE
                return TestStatus.OVERDUE

            # Attended - check pass/fail decision
            if result.passed is True:
                # Passed - check if late
                scheduled = registration.test_date.scheduled_at
                if scheduled.tzinfo is None:
                    scheduled = scheduled.replace(tzinfo=BERLIN_TZ)
                if due_date and scheduled > due_date:
                    return TestStatus.PASSED_LATE
                return TestStatus.PASSED_ON_TIME
            elif result.passed is False:
                # Explicitly graded as fail
                return TestStatus.FAILED
            else:
                # passed=None - no pass/fail decision recorded yet
                return TestStatus.PENDING_GRADE

        # Has registration but NO result yet
        return TestStatus.PENDING_GRADE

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
        """Return TestInfo list for a participant. Test results are aggregated
        by test number across every run the participant has ever been enrolled in.
        Each test's pass/fail is determined from ALL their registrations."""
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

        # Get ALL test registrations for this user in THIS course (even from past runs)
        all_course_run_ids = (
            self.db.query(CourseRun.id)
            .filter(CourseRun.course_id == self.course.id)
            .all()
        )
        all_course_run_ids = [r[0] for r in all_course_run_ids]

        # All test dates for the entire course (used to look up registrations)
        if all_course_run_ids:
            test_date_ids_for_course = (
                self.db.query(TestDate.id)
                .filter(TestDate.course_run_id.in_(all_course_run_ids))
                .all()
            )
            test_date_ids_for_course = [td[0] for td in test_date_ids_for_course]
        else:
            test_date_ids_for_course = []

        # Build all registrations across ALL runs of the course
        all_registrations = (
            self.db.query(TestRegistration)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_date_id.in_(test_date_ids_for_course) if test_date_ids_for_course else True,
            )
            .all()
        )

        # For each test, find all registrations (and their results)
        regs_by_test: dict[int, list[TestRegistration]] = {}
        for reg in all_registrations:
            if reg.test_id not in regs_by_test:
                regs_by_test[reg.test_id] = []
            regs_by_test[reg.test_id].append(reg)

        # Available test dates per test (for currently enrolled runs only)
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
            # Pick the most recent registration for display purposes
            test_registrations = regs_by_test.get(test.id, [])
            latest_registration = max(
                test_registrations,
                key=lambda r: r.registered_at,
                default=None,
            ) if test_registrations else None

            # Use the latest result for display
            test_result = latest_registration.result if latest_registration else None

            # Determine status across all registrations for this test
            # Priority: Passed > Failed (explicit) > Pending Grade > Overdue/Not yet due
            # Per spec: failed only when attended AND explicitly graded as fail

            # Check if any registration shows a passing result (attended+passed=True)
            any_passed = any(
                r.result is not None and r.result.attended and r.result.passed is True
                for r in test_registrations
            )

            # Check if the latest registration shows failure (attended+passed=False)
            latest_is_failed = (
                latest_registration is not None
                and latest_registration.result is not None
                and latest_registration.result.attended
                and latest_registration.result.passed is False
            )

            # Check if there's any pending grade situation:
            # - Has registrations but no results yet, OR
            # - Has attended registrations with passed=None (awaiting decision)
            has_pending = False
            if test_registrations:
                # All registrations have no result at all
                all_no_result = all(r.result is None for r in test_registrations)
                # Or any attended registration has no pass/fail decision yet
                attended_no_decision = any(
                    r.result is not None
                    and r.result.attended
                    and r.result.passed is None
                    for r in test_registrations
                )
                has_pending = all_no_result or attended_no_decision

            # Check if latest result shows absence past due date
            latest_absent_past_due = (
                latest_registration is not None
                and latest_registration.result is not None
                and not latest_registration.result.attended
                and due_date is not None
                and now >= due_date
            )

            # Calculate status with priority ordering
            if any_passed:
                # Check if the passing registration was late
                passed_regs = [
                    r for r in test_registrations
                    if r.result is not None and r.result.attended and r.result.passed is True
                ]
                latest_passed = max(passed_regs, key=lambda r: r.registered_at)
                scheduled = latest_passed.test_date.scheduled_at
                if scheduled.tzinfo is None:
                    scheduled = scheduled.replace(tzinfo=BERLIN_TZ)
                if due_date and scheduled > due_date:
                    status = TestStatus.PASSED_LATE
                else:
                    status = TestStatus.PASSED_ON_TIME
            elif latest_is_failed:
                # Latest attempt was attended and explicitly failed
                status = TestStatus.FAILED
            elif has_pending:
                # Awaiting grade on some attended attempts or no results yet
                status = TestStatus.PENDING_GRADE
            elif latest_absent_past_due:
                # Was absent and past due date
                status = TestStatus.OVERDUE
            elif test_registrations:
                # Has registrations but not matching other criteria
                if due_date is None or now < due_date:
                    status = TestStatus.NOT_YET_DUE
                else:
                    status = TestStatus.OVERDUE
            elif due_date is None or now < due_date:
                # No registrations, not yet past due date
                status = TestStatus.NOT_YET_DUE
            else:
                # No registrations and past due date
                status = TestStatus.OVERDUE

            available = all_test_dates.get(test.id, [])
            result.append(
                TestInfo(
                    test=test,
                    status=status,
                    due_date=due_date,
                    registration=latest_registration,
                    result=test_result,
                    available_dates=available,
                )
            )

        return result

    def get_participant_overview(self) -> list[ParticipantInfo]:
        """Return overview of all participants for instructor dashboard.
        
        Excludes:
        - Staff-role users
        - Participants who have NO enrollments in active/completed runs
          (only Demo-run enrollments)
        """
        from app.models import CourseUser

        course_users = (
            self.db.query(CourseUser)
            .filter(
                CourseUser.course_id == self.course.id,
                CourseUser.is_participant == True,  # noqa: E712
            )
            .all()
        )

        participants = []
        for cu in course_users:
            user = cu.user
            
            # Exclude staff-role users entirely
            if user.is_staff:
                continue
            
            # Count course runs (only active/completed, excluding demo)
            non_demo_enrollments = (
                self.db.query(CourseRunEnrollment)
                .join(CourseRunEnrollment.course_run)
                .filter(
                    CourseRunEnrollment.user_id == user.id,
                    CourseRun.course_id == self.course.id,
                    CourseRun.status != "demo",
                )
                .count()
            )
            
            # If participant has no enrollments in non-demo runs, exclude them
            if non_demo_enrollments == 0:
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
            # Failed count: only tests that were attended AND explicitly graded as fail
            failed_tests = sum(
                1 for ti in test_infos if ti.status == TestStatus.FAILED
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
                    failed_tests=failed_tests,
                    course_runs_count=non_demo_enrollments,
                )
            )

        return participants
