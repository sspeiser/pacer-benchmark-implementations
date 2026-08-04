from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from enum import Enum
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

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

    @property
    def label(self) -> str:
        """Human-readable status shown on the run overview."""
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
class TestSitting:
    """One test registration together with its recorded result, if any."""

    test: Test
    test_date: TestDate
    result: TestResult | None


@dataclass
class CourseRunParticipation:
    """A course run the student is (or was) enrolled in, with their sequence."""

    course_run: CourseRun
    sequence: int


@dataclass
class StudentDetail:
    """Everything the instructor's per-student detail page shows."""

    user: User
    pace: str
    participant: ParticipantInfo
    course_run_participations: list[CourseRunParticipation]
    finished_units: list[UnitInfo]
    in_progress_units: list[UnitInfo]
    test_sittings: list[TestSitting]
    next_test: Test | None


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
    failed_tests: int
    next_unit: UnitInfo | None
    next_test: TestInfo | None
    course_runs_count: int = 0
    # Run-overview-only figures, computed over the participant's whole history
    # in the course. Kept at their defaults on the course-wide overview.
    total_failed_sittings: int = 0
    open_failures: int | None = None
    days_since_last_attended: int | None = None
    registered_ahead: bool = False


@dataclass
class RunMetrics:
    """Whole-history test figures shown on a run's participant table.

    ``failed_sittings_by_test`` maps test id -> number of attended-and-failed
    sittings of that test, the per-test detail behind ``total_failed_sittings``
    and the summary's 2nd+ try column.
    """

    total_failed_sittings: int
    failed_sittings_by_test: dict[int, int]
    days_since_last_attended: int | None
    registered_ahead: bool


@dataclass
class NextTestSummary:
    """One row of the run overview's next-test summary table."""

    test: Test
    up_next: int
    second_or_later: int


class ProgressCalculator:
    def __init__(self, db: Session, course: Course) -> None:
        self.db = db
        self.course = course

    def _get_enrollments(self, user_id: int) -> list[CourseRunEnrollment]:
        """The user's enrollments in this course, excluding Demo-run enrollments.

        A Demo run is for accounts that are not genuine participants; its
        enrollments must never leak into a real run's schedule, progress or
        counts (Requirement 6).
        """
        return (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user_id,
                CourseRun.course_id == self.course.id,
                CourseRun.status != "demo",
            )
            .order_by(CourseRunEnrollment.sequence, CourseRunEnrollment.id)
            .all()
        )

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
            if result.attended:
                # The student sat the test. Attendance makes a recorded pass
                # or fail authoritative.
                if result.passed is True:
                    if due_date and registration and registration.test_date.scheduled_at > due_date:
                        return TestStatus.PASSED_LATE
                    return TestStatus.PASSED_ON_TIME
                if result.passed is False:
                    # Attended and graded as failing — the only case reported
                    # as Failed.
                    return TestStatus.FAILED
                # Attended but no pass-or-fail recorded yet: awaiting a grade,
                # never failed and never overdue.
                return TestStatus.REGISTERED_NOT_GRADED
            # Recorded absent: treated exactly as a test the student did not
            # take. It may fall due, but it is never a failure, whatever else
            # is stored against it.
            if due_date is None or now < due_date:
                return TestStatus.NOT_YET_DUE
            return TestStatus.OVERDUE
        if registration:
            # Registered but nothing recorded: awaiting a grade, not failed
            # and not overdue even once the due date has passed.
            return TestStatus.REGISTERED_NOT_GRADED
        if due_date is None or now < due_date:
            return TestStatus.NOT_YET_DUE
        return TestStatus.OVERDUE

    def get_unit_progress_for_user(self, user_id: int) -> list[UnitInfo]:
        """Return UnitInfo list for a participant."""
        now = datetime.now(tz=BERLIN_TZ)

        # Get enrollments and their runs (excluding Demo runs)
        enrollments = self._get_enrollments(user_id)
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

        Test progress is aggregated by test number across every non-Demo run the
        participant has ever been enrolled in. A result recorded in one run and
        a result recorded in another both count toward the same course progress,
        so the figures read identically regardless of which run's overview is
        open, and survive moving the participant between runs.
        """
        now = datetime.now(tz=BERLIN_TZ)

        enrollments = self._get_enrollments(user_id)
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

        # Build test registrations and results. Only registrations on non-Demo
        # runs count toward progress: a Demo-run enrollment must not leak into a
        # real run's figures (Requirement 6).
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

    def _build_participant_info(
        self,
        user: User,
        pace: str,
        unit_infos: list[UnitInfo],
        test_infos: list[TestInfo],
        course_runs_count: int = 0,
    ) -> ParticipantInfo:
        """Aggregate the per-participant figures shared by the course-wide and
        per-run participant tables."""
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
            1 for ti in test_infos if ti.status == TestStatus.FAILED
        )
        next_unit = next(
            (
                ui
                for ui in unit_infos
                if ui.status not in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE)
            ),
            None,
        )
        next_test = next(
            (
                ti
                for ti in test_infos
                if ti.status not in (TestStatus.PASSED_ON_TIME, TestStatus.PASSED_LATE)
            ),
            None,
        )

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
            course_runs_count=course_runs_count,
        )

    def get_next_not_yet_passed_tests(self, user_ids: list[int]) -> dict[int, Test | None]:
        """Return the next not-yet-passed test for each given course participant.

        The next not-yet-passed test is the lowest-numbered test of the course
        for which the user has no recorded passing result. A passing result is
        one where the participant attended and was graded as having passed; a
        test that was failed, missed, merely registered-for, or graded without
        attendance never counts, so it can still be a next not-yet-passed test.
        Demo-run results never count toward progress (Requirement 6).
        """
        if not user_ids:
            return {}
        passed_rows = (
            self.db.query(TestRegistration.user_id, Test.id)
            .join(TestRegistration.test)
            .join(TestResult, TestResult.test_registration_id == TestRegistration.id)
            .join(TestRegistration.test_date)
            .join(TestDate.course_run)
            .filter(
                TestRegistration.user_id.in_(user_ids),
                Test.course_id == self.course.id,
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == True,  # noqa: E712
                CourseRun.status != "demo",
            )
            .distinct()
            .all()
        )
        passed_by_user: dict[int, set[int]] = {}
        for user_id, test_id in passed_rows:
            passed_by_user.setdefault(user_id, set()).add(test_id)

        result: dict[int, Test | None] = {}
        for user_id in user_ids:
            passed = passed_by_user.get(user_id, set())
            result[user_id] = next(
                (test for test in self.course.tests if test.id not in passed),
                None,
            )
        return result

    def get_next_not_yet_passed_test(self, user_id: int) -> Test | None:
        """Convenience wrapper for a single participant."""
        return self.get_next_not_yet_passed_tests([user_id]).get(user_id)

    def get_course_runs_counts(self, user_ids: list[int]) -> dict[int, int]:
        """Number of non-Demo course runs each user is enrolled in.

        Demo-run enrollments never count toward a participant's Course runs
        count (Requirement 6).
        """
        if not user_ids:
            return {}
        rows = (
            self.db.query(CourseRunEnrollment.user_id, func.count(CourseRunEnrollment.id))
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id.in_(user_ids),
                CourseRun.course_id == self.course.id,
                CourseRun.status != "demo",
            )
            .group_by(CourseRunEnrollment.user_id)
            .all()
        )
        return {user_id: count for user_id, count in rows}

    def get_participant_overview(self) -> list[ParticipantInfo]:
        """Return overview of all participants for instructor dashboard.

        Staff-role users never appear on any overview (Requirement 6), and
        Demo-run enrollments contribute to no figure.
        """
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

        counts = self.get_course_runs_counts([cu.user_id for cu in course_users])

        participants = []
        for cu in course_users:
            user = cu.user
            unit_infos = self.get_unit_progress_for_user(user.id)
            test_infos = self.get_test_progress_for_user(user.id)
            participants.append(
                self._build_participant_info(
                    user, cu.pace, unit_infos, test_infos,
                    course_runs_count=counts.get(user.id, 0),
                )
            )

        return participants

    def _get_run_metrics(self, user_ids: list[int]) -> dict[int, RunMetrics]:
        """Whole-history test metrics for a run's participant table.

        Computed over every non-Demo run of the course (Requirement 6): the
        total number of failed sittings, the failed sittings broken down by
        test, the whole days since the participant's most recent attended test,
        and whether any of their registrations is for a still-future date.
        """
        if not user_ids:
            return {}
        now = datetime.now(tz=BERLIN_TZ)
        registrations = (
            self.db.query(TestRegistration)
            .options(
                selectinload(TestRegistration.result),
                selectinload(TestRegistration.test_date),
            )
            .join(TestRegistration.test)
            .filter(Test.course_id == self.course.id)
            .join(TestRegistration.test_date)
            .join(TestDate.course_run)
            .filter(
                TestRegistration.user_id.in_(user_ids),
                CourseRun.status != "demo",
            )
            .all()
        )
        failed_by_test: dict[int, dict[int, int]] = {uid: {} for uid in user_ids}
        last_attended: dict[int, datetime] = {}
        registered_ahead: dict[int, bool] = {uid: False for uid in user_ids}
        for reg in registrations:
            if reg.test_date.scheduled_at > now:
                registered_ahead[reg.user_id] = True
            result = reg.result
            if result is not None and result.attended:
                if result.passed is False:
                    failed_by_test[reg.user_id][reg.test_id] = (
                        failed_by_test[reg.user_id].get(reg.test_id, 0) + 1
                    )
                attended_at = reg.test_date.scheduled_at
                if reg.user_id not in last_attended or attended_at > last_attended[reg.user_id]:
                    last_attended[reg.user_id] = attended_at

        metrics: dict[int, RunMetrics] = {}
        for uid in user_ids:
            most_recent = last_attended.get(uid)
            days_since = (now.date() - most_recent.date()).days if most_recent is not None else None
            metrics[uid] = RunMetrics(
                total_failed_sittings=sum(failed_by_test[uid].values()),
                failed_sittings_by_test=failed_by_test[uid],
                days_since_last_attended=days_since,
                registered_ahead=registered_ahead.get(uid, False),
            )
        return metrics

    def get_run_participant_overview(
        self, course_run: CourseRun
    ) -> tuple[list[ParticipantInfo], list[NextTestSummary]]:
        """Overview figures for exactly the participants enrolled in one run.

        Progress is still computed the course-wide way — aggregated across every
        run the participant is enrolled in — but the roster is scoped to the
        run. Staff-role users never appear (Requirement 6). Returns the
        participant rows together with the run's next-test summary, where each
        test lists how many of the run's participants have it next and how many
        of those are on a second-or-later try.
        """
        from app.models import CourseUser

        course_users = {
            cu.user_id: cu
            for cu in self.db.query(CourseUser)
            .filter(CourseUser.course_id == self.course.id)
            .all()
        }

        enrollments = (
            self.db.query(CourseRunEnrollment)
            .join(CourseRunEnrollment.user)
            .filter(
                CourseRunEnrollment.course_run_id == course_run.id,
                User.is_staff == False,  # noqa: E712
            )
            .order_by(CourseRunEnrollment.enrolled_at, CourseRunEnrollment.id)
            .all()
        )
        user_ids = [e.user_id for e in enrollments]

        counts = self.get_course_runs_counts(user_ids)
        next_tests = self.get_next_not_yet_passed_tests(user_ids)
        metrics = self._get_run_metrics(user_ids)

        participants = []
        for enrollment in enrollments:
            user = enrollment.user
            unit_infos = self.get_unit_progress_for_user(user.id)
            test_infos = self.get_test_progress_for_user(user.id)
            cu = course_users.get(user.id)
            pace = cu.pace if cu else "normal"
            info = self._build_participant_info(
                user, pace, unit_infos, test_infos,
                course_runs_count=counts.get(user.id, 0),
            )
            metric = metrics.get(user.id)
            if metric is not None:
                info.total_failed_sittings = metric.total_failed_sittings
                info.days_since_last_attended = metric.days_since_last_attended
                info.registered_ahead = metric.registered_ahead
            next_test = next_tests.get(user.id)
            info.open_failures = (
                metric.failed_sittings_by_test.get(next_test.id, 0)
                if next_test is not None and metric is not None
                else None
            )
            participants.append(info)

        summary: list[NextTestSummary] = []
        for test in self.course.tests:
            up_next_ids = [uid for uid, t in next_tests.items() if t is not None and t.id == test.id]
            second_or_later = 0
            for uid in up_next_ids:
                metric = metrics.get(uid)
                if metric is not None and metric.failed_sittings_by_test.get(test.id, 0) >= 1:
                    second_or_later += 1
            summary.append(
                NextTestSummary(
                    test=test,
                    up_next=len(up_next_ids),
                    second_or_later=second_or_later,
                )
            )

        return participants, summary

    def get_student_detail(self, user_id: int) -> StudentDetail | None:
        """Everything the instructor's per-student page shows for one participant.

        Figures are computed the course-wide way — aggregated across every
        non-Demo run the participant is enrolled in — so the headline statistics
        match the run overview exactly. The course-run participations and test
        sittings are listed whole (Requirement 6 of the student-detail change).
        Returns None when the user is not a participant of this course.
        """
        user = self.db.get(User, user_id)
        if user is None or user.is_staff:
            return None

        from app.models import CourseUser

        cu = (
            self.db.query(CourseUser)
            .filter(CourseUser.user_id == user_id, CourseUser.course_id == self.course.id)
            .first()
        )
        pace = cu.pace if cu else "normal"

        unit_infos = self.get_unit_progress_for_user(user_id)
        test_infos = self.get_test_progress_for_user(user_id)
        course_runs_count = self.get_course_runs_counts([user_id]).get(user_id, 0)
        metric = self._get_run_metrics([user_id]).get(user_id)
        next_test = self.get_next_not_yet_passed_test(user_id)

        participant = self._build_participant_info(
            user, pace, unit_infos, test_infos, course_runs_count=course_runs_count
        )
        if metric is not None:
            participant.total_failed_sittings = metric.total_failed_sittings
            participant.days_since_last_attended = metric.days_since_last_attended
            participant.registered_ahead = metric.registered_ahead
            participant.open_failures = (
                metric.failed_sittings_by_test.get(next_test.id, 0)
                if next_test is not None
                else None
            )

        enrollments = (
            self.db.query(CourseRunEnrollment)
            .options(selectinload(CourseRunEnrollment.course_run))
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.user_id == user_id,
                CourseRun.course_id == self.course.id,
                CourseRun.status != "demo",
            )
            .order_by(CourseRun.start_date, CourseRunEnrollment.id)
            .all()
        )
        if cu is None and not enrollments:
            return None

        course_run_participations = [
            CourseRunParticipation(course_run=e.course_run, sequence=e.sequence)
            for e in enrollments
        ]

        registrations = (
            self.db.query(TestRegistration)
            .options(
                selectinload(TestRegistration.test),
                selectinload(TestRegistration.test_date),
                selectinload(TestRegistration.result),
            )
            .join(TestRegistration.test)
            .filter(Test.course_id == self.course.id)
            .join(TestRegistration.test_date)
            .join(TestDate.course_run)
            .filter(
                TestRegistration.user_id == user_id,
                CourseRun.status != "demo",
            )
            .order_by(TestDate.scheduled_at, TestRegistration.id)
            .all()
        )
        test_sittings = [
            TestSitting(test=reg.test, test_date=reg.test_date, result=reg.result)
            for reg in registrations
        ]

        finished_units = [
            ui
            for ui in unit_infos
            if ui.progress is not None and ui.progress.finished_at is not None
        ]
        in_progress_units = [
            ui
            for ui in unit_infos
            if ui.progress is not None
            and ui.progress.started_at is not None
            and ui.progress.finished_at is None
        ]

        return StudentDetail(
            user=user,
            pace=pace,
            participant=participant,
            course_run_participations=course_run_participations,
            finished_units=finished_units,
            in_progress_units=in_progress_units,
            test_sittings=test_sittings,
            next_test=next_test,
        )
