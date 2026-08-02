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
    REGISTERED_NOT_GRADED = "registered_not_graded"
    PASSED_ON_TIME = "passed_on_time"
    PASSED_LATE = "passed_late"
    FAILED = "failed"
    PENDING_GRADE = "pending_grade"

    @property
    def css_class(self) -> str:
        return {
            "not_yet_due": "status-grey",
            "overdue": "status-red",
            "registered_not_graded": "status-registered",
            "passed_on_time": "status-passed",
            "passed_late": "status-passed",
            "failed": "status-failed",
            "pending_grade": "status-grey",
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
            "pending_grade": "Pending grade",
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
    failed_tests: int
    total_tests: int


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
        # Requirement 4: Passed requires attended + passing result.
        if result and result.attended and result.passed is True:
            if due_date and registration and registration.test_date.scheduled_at > due_date:
                return TestStatus.PASSED_LATE
            return TestStatus.PASSED_ON_TIME

        # Requirement 3: registered or sat, no pass/fail yet → Pending grade.
        if (registration or (result and result.attended)) and not (result and result.passed is not None):
            return TestStatus.PENDING_GRADE

        # Requirement 1: attended AND graded as failing → Failed.
        if result and result.attended and result.passed is False:
            return TestStatus.FAILED

        # Everything else: past due means Overdue, before means Not yet due.
        # This covers: never registered, absent (registered or not), and
        # other combinations where no passing/attended/graded combination applies.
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

        # Build test registrations and results — cross-run aggregation.
        # Multiple registrations for the same test across runs should show the best result.
        registrations = (
            self.db.query(TestRegistration)
            .filter(TestRegistration.user_id == user_id)
            .join(TestRegistration.test)
            .filter(Test.course_id == self.course.id)
            .all()
        )

        # Group by test_id — keep latest result and latest registration per test.
        test_best_result: dict[int, TestResult | None] = {}  # latest valid result
        test_latest_reg: dict[int, TestRegistration] = {}    # most recent registration
        for reg in registrations:
            if reg.test_id not in test_latest_reg or reg.registered_at > test_latest_reg[reg.test_id].registered_at:
                test_latest_reg[reg.test_id] = reg
            if reg.result is not None:
                prev = test_best_result.get(reg.test_id)
                if prev is None or reg.result.recorded_at > prev.recorded_at:
                    test_best_result[reg.test_id] = reg.result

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
            registration = test_latest_reg.get(test.id)
            test_result = test_best_result.get(test.id)
            # Use the latest registration's result as fallback.
            if test_result is None and registration is not None:
                test_result = registration.result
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

    def _get_real_enrollments_for_user(self, user_id: int) -> list[CourseRunEnrollment]:
        """Return enrollments that contribute to real figures (exclude demo runs)."""
        return [
            e for e in self._get_all_enrollments_for_user(user_id)
            if e.course_run.status != "demo"
        ]

    def _get_all_enrollments_for_user(self, user_id: int) -> list[CourseRunEnrollment]:
        """Return all enrollments for a user across this course."""
        return (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user_id,
                CourseRun.course_id == self.course.id,
            )
            .all()
        )

    def _get_enrollments_for_course_run(self, course_run_id: int) -> list[CourseRunEnrollment]:
        """Return all enrollments for a specific course run."""
        return (
            self.db.query(CourseRunEnrollment)
            .filter(CourseRunEnrollment.course_run_id == course_run_id)
            .all()
        )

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
            # Exclude staff from participant overview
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
            failed_tests = sum(
                1
                for ti in test_infos
                if ti.result is not None and ti.result.attended and ti.result.passed is False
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
                    failed_tests=failed_tests,
                    total_units=len(unit_infos),
                    passed_tests=passed_tests,
                    total_tests=len(test_infos),
                )
            )

        return participants

    def get_run_participants(self, course_run_id: int) -> list[dict]:
        """Return participant data scoped to a single course run's enrolled roster.

        Results are cross-run aggregated (test progress across all runs the user is
        enrolled in), staff users are excluded, and Demo-only enrollments do not
        appear on Active/Completed run overviews.
        """
        current_run = (
            self.db.query(CourseRun)
            .filter(CourseRun.id == course_run_id)
            .one()
        )
        is_demo_run = current_run.status == "demo"

        enrollments = [
            e for e in self._get_enrollments_for_course_run(course_run_id)
            if not e.user.is_staff
        ]

        if not enrollments:
            return []

        now = datetime.now(tz=BERLIN_TZ)

        results: list[dict] = []
        for enr in enrollments:
            user = enr.user

            # Collect every run this user is enrolled in (cross-run).
            all_user_enrs = self._get_all_enrollments_for_user(user.id)
            real_enrs = [e for e in all_user_enrs if e.course_run.status != "demo"]

            # Exclude Demo-only users from Active/Completed overviews.
            if not is_demo_run and not real_enrs:
                continue

            pace = "normal"

            # Build schedule from the real (non-demo) enrollments for this user.
            runs_for_schedule = [e.course_run for e in real_enrs] if real_enrs else [enr.course_run]
            schedule = self._build_schedule("normal", runs_for_schedule)

            # Unit progress
            unit_ids = [u.id for u in self.course.units]
            unit_records: dict[int, UnitProgress] = {}
            if unit_ids:
                records = (
                    self.db.query(UnitProgress)
                    .filter(UnitProgress.user_id == user.id, UnitProgress.unit_id.in_(unit_ids))
                    .all()
                )
                unit_records = {r.unit_id: r for r in records}

            completed_units = 0
            total_units = len(self.course.units)
            next_unit_title = None
            for unit in self.course.units:
                prog = unit_records.get(unit.id)
                if prog and prog.finished_at:
                    completed_units += 1
                elif prog is None and next_unit_title is None:
                    next_unit_title = f"Unit {unit.running_number}"

            # Cross-run test aggregation.
            test_ids = [t.id for t in self.course.tests]
            all_regs = (
                self.db.query(TestRegistration)
                .filter(TestRegistration.user_id == user.id, TestRegistration.test_id.in_(test_ids))
                .all()
            )

            # Build per-test aggregation.
            test_latest_result: dict[int, TestResult | None] = {}  # latest valid result per test
            test_latest_reg: dict[int, TestRegistration] = {}    # most recent registration per test
            for r in all_regs:
                if r.test_id not in test_latest_reg or r.registered_at > test_latest_reg[r.test_id].registered_at:
                    test_latest_reg[r.test_id] = r

            passed_tests = 0
            failed_tests = 0
            total_tests = len(self.course.tests)
            next_test_title = None
            for test in self.course.tests:
                reg = test_latest_reg.get(test.id)
                if reg is not None and reg.result is not None:
                    test_latest_result[test.id] = reg.result

            # Count passed/failed by latest result per test.
            for test in self.course.tests:
                res = test_latest_result.get(test.id)
                if res is None:
                    if next_test_title is None:
                        next_test_title = f"Test {test.running_number}"
                    continue
                if res.attended and res.passed is True:
                    passed_tests += 1
                elif res.attended and res.passed is False:
                    failed_tests += 1

            # Status determination (same thresholds as get_participant_overview)
            overdue_units = 0
            overdue_tests = 0
            for unit in self.course.units:
                prog = unit_records.get(unit.id)
                due = schedule.get(unit.id)
                if due and now > due:
                    if prog is None or not prog.finished_at:
                        overdue_units += 1
            for test in self.course.tests:
                reg = test_latest_reg.get(test.id)
                if reg is not None:
                    td = reg.test_date
                    if td:
                        sched = td.scheduled_at
                        if sched.tzinfo is None:
                            sched = sched.replace(tzinfo=BERLIN_TZ)
                        if now > sched and (not reg.result):
                            overdue_tests += 1

            if overdue_units >= 4 or overdue_tests >= 2:
                p_status = "red"
            elif overdue_units >= 2 or overdue_tests >= 1:
                p_status = "yellow"
            else:
                p_status = "green"

            results.append({
                "user_id": user.id,
                "username": user.username,
                "email": user.email,
                "full_name": user.full_name,
                "pace": pace,
                "completed_units": completed_units,
                "total_units": total_units,
                "passed_tests": passed_tests,
                "failed_tests": failed_tests,
                "total_tests": total_tests,
                "next_unit": next_unit_title,
                "next_test": next_test_title,
                "p_status": p_status,
                "enrollment_count": len(real_enrs),
                "_demo_only": not real_enrs and all(e.course_run.status == "demo" for e in all_user_enrs),
            })

        return results
