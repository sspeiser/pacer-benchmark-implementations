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
    failed_tests: int = 0
    course_runs: int = 0
    next_unit: str = "—"
    next_test: str = "—"
    next_test_id: int | None = None
    open_failures: int | None = None
    days_since_last_attended: int | None = None
    registered_ahead: bool = False
    username: str = ""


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
        # Attendance is authoritative.  An absent result is equivalent to a
        # test that was not taken, even if an inconsistent outcome was stored.
        if result and result.attended:
            if result.passed is True:
                if due_date and registration and registration.test_date.scheduled_at > due_date:
                    return TestStatus.PASSED_LATE
                return TestStatus.PASSED_ON_TIME
            if result.passed is False:
                return TestStatus.FAILED
            return TestStatus.REGISTERED_NOT_GRADED
        if registration and result is None:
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
        # Demo runs are isolated from real participant progress.
        runs = [e.course_run for e in enrollments if e.course_run.status != "demo"]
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
            .join(TestRegistration.test_date)
            .join(TestDate.course_run)
            .filter(Test.course_id == self.course.id, CourseRun.status != "demo")
            .all()
        )
        reg_by_test: dict[int, TestRegistration] = {}
        for reg in registrations:
            # Aggregate by test number. A pass wins over a failure from another run;
            # otherwise retain the most recently recorded attempt.
            current = reg_by_test.get(reg.test_id)
            if current is None or (reg.result and reg.result.passed) or reg.registered_at > current.registered_at:
                reg_by_test[reg.test_id] = reg
        # Results from a former non-demo enrollment remain part of the history;
        # only demo-run registrations are excluded above.
        reg_by_test = {}
        for reg in registrations:
            current = reg_by_test.get(reg.test_id)
            if current is None or (reg.result and reg.result.passed) or reg.registered_at > current.registered_at:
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

    def _history_registrations(self, user_id: int) -> list[TestRegistration]:
        """Return all non-demo course registrations for a user's course history."""
        return (
            self.db.query(TestRegistration)
            .join(TestRegistration.test)
            .join(TestRegistration.test_date)
            .join(TestDate.course_run)
            .filter(
                TestRegistration.user_id == user_id,
                Test.course_id == self.course.id,
                CourseRun.status != "demo",
            )
            .all()
        )

    def _history_test_metrics(self, user_id: int) -> tuple[int, Test | None, int | None, int | None, bool]:
        """Calculate test metrics from every non-demo run in the course history."""
        registrations = self._history_registrations(user_id)
        passed_ids = {
            reg.test_id for reg in registrations
            if reg.result and reg.result.attended and reg.result.passed is True
        }
        next_test = next((test for test in self.course.tests if test.id not in passed_ids), None)
        failed = [
            reg for reg in registrations
            if reg.result and reg.result.attended and reg.result.passed is False
        ]
        open_failures = sum(reg.test_id == next_test.id for reg in failed) if next_test else None
        attended_dates = [reg.test_date.scheduled_at for reg in registrations if reg.result and reg.result.attended]
        last_attended = max(attended_dates).date() if attended_dates else None
        days_since = (datetime.now(BERLIN_TZ).date() - last_attended).days if last_attended else None
        today = datetime.now(BERLIN_TZ).date()
        registered_ahead = any(reg.test_date.scheduled_at.date() > today for reg in registrations)
        return len(failed), next_test, open_failures, days_since, registered_ahead

    def get_participant_overview_for_run(self, course_run: CourseRun) -> list[ParticipantInfo]:
        """Return progress for precisely the participants enrolled in one run."""
        from app.models import CourseUser
        enrollments = (
            self.db.query(CourseRunEnrollment)
            .filter(CourseRunEnrollment.course_run_id == course_run.id)
            .order_by(CourseRunEnrollment.enrolled_at)
            .all()
        )
        enrollments = [e for e in enrollments if not e.user.is_staff and course_run.status != "demo"]
        now = datetime.now(tz=BERLIN_TZ)
        result: list[ParticipantInfo] = []
        for enrollment in enrollments:
            user = enrollment.user
            cu = self.db.query(CourseUser).filter(
                CourseUser.user_id == user.id, CourseUser.course_id == self.course.id
            ).first()
            pace = cu.pace if cu else "normal"
            schedule = self._build_schedule(pace, [course_run])
            progresses = {p.unit_id: p for p in self.db.query(UnitProgress).filter(
                UnitProgress.user_id == user.id,
                UnitProgress.unit_id.in_([u.id for u in self.course.units]),
            ).all()} if self.course.units else {}
            units = [UnitInfo(u, self._calculate_unit_status(progresses.get(u.id), schedule.get(u.id), now), schedule.get(u.id), progresses.get(u.id)) for u in self.course.units]
            # Use the same cross-run, non-demo aggregate as the participant Tests page.
            total_failures, next_test_obj, open_failures, days_since_attended, registered_ahead = self._history_test_metrics(user.id)
            all_enrollments = self.db.query(CourseRunEnrollment).join(CourseRunEnrollment.course_run).filter(
                CourseRunEnrollment.user_id == user.id, CourseRun.course_id == self.course.id,
                CourseRun.status != "demo",
            ).all()
            run_ids = [e.course_run_id for e in all_enrollments]
            dates = self.db.query(TestDate).filter(TestDate.course_run_id == course_run.id).all()
            all_dates = self.db.query(TestDate).filter(TestDate.course_run_id.in_(run_ids)).all() if run_ids else []
            date_ids = [d.id for d in all_dates]
            regs = self.db.query(TestRegistration).filter(TestRegistration.user_id == user.id, TestRegistration.test_date_id.in_(date_ids)).all() if date_ids else []
            reg_by_test: dict[int, TestRegistration] = {}
            for r in regs:
                old = reg_by_test.get(r.test_id)
                if old is None or (r.result and r.result.passed) or r.registered_at > old.registered_at:
                    reg_by_test[r.test_id] = r
            tests = []
            for t in self.course.tests:
                registration = reg_by_test.get(t.id)
                test_result = registration.result if registration else None
                due_date = schedule.get(t.after_unit_id) if t.after_unit_id else None
                tests.append(TestInfo(
                    t, self._calculate_test_status(t, due_date, registration, test_result, now),
                    due_date, registration, test_result, dates,
                ))
            overdue_units = sum(u.status in (UnitStatus.NOT_STARTED, UnitStatus.BEHIND) for u in units)
            overdue_tests = sum(t.status == TestStatus.OVERDUE for t in tests)
            failed = total_failures
            completed = sum(u.status in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE) for u in units)
            passed = sum(t.status in (TestStatus.PASSED_ON_TIME, TestStatus.PASSED_LATE) for t in tests)
            status = ParticipantStatus.RED if overdue_units >= 4 or overdue_tests >= 2 else ParticipantStatus.YELLOW if overdue_units >= 2 or overdue_tests >= 1 else ParticipantStatus.GREEN
            next_u = next((u.unit.title for u in units if u.status not in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE)), "—")
            next_t = next_test_obj.title if next_test_obj else "—"
            run_count = self.db.query(CourseRunEnrollment).join(CourseRunEnrollment.course_run).filter(
                CourseRunEnrollment.user_id == user.id, CourseRun.course_id == self.course.id,
                CourseRun.status != "demo",
            ).count()
            result.append(ParticipantInfo(
                user.id, user.email, user.full_name, pace, overdue_units, overdue_tests,
                status, completed, len(units), passed, len(tests), failed, run_count,
                next_u, next_t, next_test_obj.id if next_test_obj else None,
                open_failures, days_since_attended, registered_ahead, user.username,
            ))
        return result

    def get_participant_overview(self) -> list[ParticipantInfo]:
        """Return overview of all participants for instructor dashboard."""
        from app.models import CourseUser

        course_users = (
            self.db.query(CourseUser)
            .join(CourseUser.user)
            .filter(CourseUser.course_id == self.course.id, CourseUser.is_participant == True, User.is_staff == False)  # noqa: E712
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
                    course_runs=self.db.query(CourseRunEnrollment).join(CourseRunEnrollment.course_run).filter(CourseRunEnrollment.user_id == user.id, CourseRun.course_id == self.course.id, CourseRun.status != "demo").count(),
                    username=user.username,
                )
            )

        return participants
