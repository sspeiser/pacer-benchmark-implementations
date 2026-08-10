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
            "pending_grade": "status-pending-grade",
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
    next_unit: str = ""
    next_test: str = ""
    course_run_count: int = 0
    username: str = ""
    # New metrics for run overview (Requirements 1-4)
    total_failed_sittings: int = 0
    open_failures: int | None = None  # None means no next test (passed everything)
    days_since_last_attended: int | None = None  # None means never attended a test
    has_future_registration: bool = False
    next_test_number: int | None = None


@dataclass
class NextTestSummaryRow:
    """Summary row for the next-test summary table."""

    test_number: int
    test_title: str
    up_next: int
    second_or_later_try: int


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
            if result.passed:
                if due_date and registration and registration.test_date.scheduled_at > due_date:
                    return TestStatus.PASSED_LATE
                return TestStatus.PASSED_ON_TIME
            return TestStatus.FAILED
        if registration:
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
        """Return TestInfo list for a participant.

        Test results are aggregated by test number across every run the
        participant is enrolled in — so progress reads the same regardless
        of which run's overview happens to be open.
        """
        now = datetime.now(tz=BERLIN_TZ)

        # Get all enrollments for this course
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

        from app.models import CourseUser

        cu = (
            self.db.query(CourseUser)
            .filter(CourseUser.user_id == user_id, CourseUser.course_id == self.course.id)
            .first()
        )
        pace = cu.pace if cu else "normal"
        unit_schedule = self._build_schedule(pace, runs)

        # Build aggregated test registrations and results by test number.
        # Across all enrollments, collect every registration for each test.
        # A test is "passed" if any registration resulted in a pass.
        # A test is "failed" only if it has been graded but no pass exists.
        registrations = (
            self.db.query(TestRegistration)
            .filter(TestRegistration.user_id == user_id)
            .join(TestRegistration.test)
            .filter(Test.course_id == self.course.id)
            .all()
        )

        # Group all results by test running_number
        # A test is "passed" if any registration resulted in a pass.
        # A test is "failed" ONLY when attended=True AND passed=False.
        # A test with no pass/fail recorded is pending grade (never failed/overdue).
        # An absent test (attended=False) is treated as not taken.
        passed_by_test_num: dict[int, bool] = {}
        failed_by_test_num: dict[int, bool] = {}  # attended + explicitly graded fail
        not_graded_by_test_num: dict[int, bool] = {}  # has reg/result but no pass/fail yet
        absent_by_test_num: dict[int, bool] = {}  # explicitly marked as absent
        reg_by_test_num: dict[int, TestRegistration] = {}  # most recent for display
        result_by_test_num: dict[int, TestResult] = {}

        for reg in registrations:
            test_num = reg.test.running_number
            if test_num not in reg_by_test_num or reg.registered_at > reg_by_test_num[test_num].registered_at:
                reg_by_test_num[test_num] = reg

            result_obj = reg.result
            if result_obj is not None:
                result_by_test_num[test_num] = result_obj
                if result_obj.passed is True:
                    passed_by_test_num[test_num] = True
                elif result_obj.attended and result_obj.passed is False:
                    # Attended + explicitly graded as fail — this is a failure
                    failed_by_test_num[test_num] = True
                elif not result_obj.attended:
                    # Absent — attendance is authoritative; treat as "not taken"
                    absent_by_test_num[test_num] = True
                else:
                    # Attended (attended=True) but no pass/fail recorded → pending grade
                    not_graded_by_test_num[test_num] = True
            else:
                # Registration exists but no TestResult → awaiting results
                not_graded_by_test_num[test_num] = True

        # Available test dates per test (for enrolled runs)
        all_test_dates: dict[int, list[TestDate]] = {}
        enrolled_run_ids = [r.id for r in runs]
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

        result_list = []
        for test in self.course.tests:
            due_date = unit_schedule.get(test.after_unit_id) if test.after_unit_id else None
            registration = reg_by_test_num.get(test.running_number)
            test_result = result_by_test_num.get(test.running_number)

            # Determine status with priority: passed > failed > pending_grade > absent/overdue
            is_passed = passed_by_test_num.get(test.running_number, False)
            has_failed = failed_by_test_num.get(test.running_number, False)
            has_not_graded = not_graded_by_test_num.get(test.running_number, False)
            has_absent = absent_by_test_num.get(test.running_number, False)

            if is_passed:
                # Check if any passed result was late
                status = TestStatus.PASSED_ON_TIME
                if registration and registration.result and registration.result.passed:
                    reg_dt = registration.test_date.scheduled_at
                    if due_date and reg_dt > due_date:
                        status = TestStatus.PASSED_LATE
            elif has_failed:
                # Only attended + graded as fail counts as failed
                status = TestStatus.FAILED
            elif has_not_graded:
                # Registered or attended but no pass/fail recorded yet.
                # This is NEVER failed and NEVER overdue per the spec.
                status = TestStatus.PENDING_GRADE
            elif has_absent:
                # Explicitly absent — treated as "not taken".
                # Overdue if past due date, not yet due otherwise.
                if due_date is None or now < due_date:
                    status = TestStatus.NOT_YET_DUE
                else:
                    status = TestStatus.OVERDUE
            elif registration:
                # Has registration but nothing above matched — should not happen,
                # but fallback to pending grade (safe default)
                status = TestStatus.PENDING_GRADE
            elif due_date and now >= due_date:
                status = TestStatus.OVERDUE
            else:
                status = TestStatus.NOT_YET_DUE

            available = all_test_dates.get(test.id, [])
            result_list.append(
                TestInfo(
                    test=test,
                    status=status,
                    due_date=due_date,
                    registration=registration,
                    result=test_result if test_result else (registration.result if registration else None),
                    available_dates=available,
                )
            )

        return result_list

    # ---- Helper methods for run-overview metrics (Requirements 1-6) ----

    def _count_total_failed_sittings(self, user_id: int) -> int:
        """Count total failed sittings across all tests/runs.

        A failed sitting = attended=True AND passed=False in a TestResult.
        Failing the same test twice counts as two.
        """
        count = (
            self.db.query(TestResult)
            .join(TestRegistration, TestRegistration.id == TestResult.test_registration_id)
            .join(Test, Test.id == TestRegistration.test_id)
            .filter(
                TestRegistration.user_id == user_id,
                Test.course_id == self.course.id,
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == False,  # noqa: E712
            )
            .count()
        )
        return count

    def _find_next_test(self, user_id: int) -> Test | None:
        """Return the lowest-numbered test with no recorded passing result."""
        tests = (
            self.db.query(Test)
            .filter(Test.course_id == self.course.id)
            .order_by(Test.running_number)
            .all()
        )
        for test in tests:
            has_passing = (
                self.db.query(TestResult)
                .join(TestRegistration, TestRegistration.id == TestResult.test_registration_id)
                .filter(
                    TestRegistration.user_id == user_id,
                    TestRegistration.test_id == test.id,
                    TestResult.attended == True,  # noqa: E712
                    TestResult.passed == True,  # noqa: E712
                )
                .count()
                > 0
            )
            if not has_passing:
                return test
        return None

    def _count_failed_sittings_for_test(self, user_id: int, test_id: int) -> int:
        """Count failed sittings for a specific test."""
        count = (
            self.db.query(TestResult)
            .join(TestRegistration, TestRegistration.id == TestResult.test_registration_id)
            .filter(
                TestRegistration.user_id == user_id,
                TestRegistration.test_id == test_id,
                TestResult.attended == True,  # noqa: E712
                TestResult.passed == False,  # noqa: E712
            )
            .count()
        )
        return count

    def _days_since_last_attended(self, user_id: int) -> int | None:
        """Return whole days since the most recent attended test, or None."""
        now = datetime.now(tz=BERLIN_TZ)
        latest_attended = (
            self.db.query(TestDate.scheduled_at)
            .join(TestRegistration, TestRegistration.test_date_id == TestDate.id)
            .join(TestResult, TestResult.test_registration_id == TestRegistration.id)
            .join(Test, Test.id == TestRegistration.test_id)
            .filter(
                TestRegistration.user_id == user_id,
                Test.course_id == self.course.id,
                TestResult.attended == True,  # noqa: E712
            )
            .order_by(TestDate.scheduled_at.desc())
            .first()
        )
        if latest_attended is None:
            return None
        scheduled = latest_attended[0]
        if scheduled.tzinfo is None:
            scheduled = scheduled.replace(tzinfo=BERLIN_TZ)
        delta = now - scheduled
        return delta.days

    def _has_future_registration(self, user_id: int) -> bool:
        """Check if user has any registration for a future test date."""
        now = datetime.now(tz=BERLIN_TZ)
        count = (
            self.db.query(TestRegistration)
            .join(TestDate, TestDate.id == TestRegistration.test_date_id)
            .filter(
                TestRegistration.user_id == user_id,
                TestDate.scheduled_at > now,
            )
            .count()
        )
        return count > 0

    def get_next_test_summary(
        self, course_run_id: int, participants: list[ParticipantInfo]
    ) -> list[NextTestSummaryRow]:
        """Build the next-test summary for this run's participants.

        For each test in the course, count how many participants have it as
        their next test, and of those, how many have at least one failed sitting.
        """
        # Build a map: test_number -> list of participant user_ids who have it next
        next_test_map: dict[int, list[int]] = {}
        for p in participants:
            if p.next_test_number is not None:
                next_test_map.setdefault(p.next_test_number, []).append(p.user_id)

        rows: list[NextTestSummaryRow] = []
        for test in self.course.tests:
            users_with_this_next = next_test_map.get(test.running_number, [])
            up_next = len(users_with_this_next)

            # Count how many of those have at least one failed sitting of this test
            second_or_later = 0
            for uid in users_with_this_next:
                failed_count = self._count_failed_sittings_for_test(uid, test.id)
                if failed_count > 0:
                    second_or_later += 1

            rows.append(
                NextTestSummaryRow(
                    test_number=test.running_number,
                    test_title=test.title,
                    up_next=up_next,
                    second_or_later_try=second_or_later,
                )
            )
        return rows

    def _build_participant_info(self, user_id: int, pace: str) -> ParticipantInfo:
        """Build a ParticipantInfo for a given user."""
        from app.models import User as UserModel

        user = self.db.get(UserModel, user_id)
        if not user:
            raise ValueError(f"User {user_id} not found")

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
            1 for ti in test_infos
            if ti.status in (TestStatus.PASSED_ON_TIME, TestStatus.PASSED_LATE)
        )
        failed_tests = sum(
            1 for ti in test_infos
            if ti.status == TestStatus.FAILED
        )

        # Determine next unit (first not-completed unit)
        next_unit = ""
        for ui in unit_infos:
            if ui.status not in (UnitStatus.COMPLETED, UnitStatus.COMPLETED_LATE):
                next_unit = ui.unit.title
                break

        # Determine next test (first not-passed test)
        next_test = ""
        for ti in test_infos:
            if ti.status not in (TestStatus.PASSED_ON_TIME, TestStatus.PASSED_LATE):
                next_test = ti.test.title
                break

        if overdue_units >= 4 or overdue_tests >= 2:
            status = ParticipantStatus.RED
        elif overdue_units >= 2 or overdue_tests >= 1:
            status = ParticipantStatus.YELLOW
        else:
            status = ParticipantStatus.GREEN

        return ParticipantInfo(
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            username=user.username or user.full_name,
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
        )

    def get_participant_overview(self) -> list[ParticipantInfo]:
        """Return overview of all participants for instructor dashboard.

        Excludes staff-role users from progression figures.
        """
        from app.models import CourseUser, User as UserModel

        course_users = (
            self.db.query(CourseUser)
            .join(UserModel, UserModel.id == CourseUser.user_id)
            .filter(
                CourseUser.course_id == self.course.id,
                CourseUser.is_participant == True,  # noqa: E712
                UserModel.is_staff == False,  # noqa: E712
            )
            .all()
        )

        participants = []
        for cu in course_users:
            user = cu.user
            info = self._build_participant_info(user.id, cu.pace)
            participants.append(info)

        return participants

    def get_run_participant_overview(self, course_run_id: int) -> list[ParticipantInfo]:
        """Return overview of participants enrolled in a specific course run.

        Excludes staff-role users and Demo-run enrollments from progression figures.
        Course runs count reflects all non-Demo enrollments the participant holds.
        """
        # Get the user_ids enrolled in this run (exclude demo-run enrollments)
        enrollment_rows = (
            self.db.query(CourseRunEnrollment.user_id)
            .join(CourseRunEnrollment.course_run)
            .filter(
                CourseRunEnrollment.course_run_id == course_run_id,
                CourseRun.status != "demo",
            )
            .all()
        )
        enrollment_user_ids = [row[0] for row in enrollment_rows]

        if not enrollment_user_ids:
            return []

        from app.models import CourseUser, User as UserModel

        # Get the user info for each enrolled participant — exclude staff users
        users = (
            self.db.query(UserModel)
            .join(CourseUser, CourseUser.user_id == UserModel.id)
            .filter(
                CourseUser.course_id == self.course.id,
                CourseUser.is_participant == True,  # noqa: E712
                UserModel.id.in_(enrollment_user_ids),
                UserModel.is_staff == False,  # noqa: E712
            )
            .all()
        )

        # Pre-compute course_run_count per user (non-Demo enrollments across all runs of this course)
        run_counts: dict[int, int] = {}
        for user in users:
            count = (
                self.db.query(CourseRunEnrollment)
                .join(CourseRunEnrollment.course_run)
                .filter(
                    CourseRunEnrollment.user_id == user.id,
                    CourseRun.course_id == self.course.id,
                    CourseRun.status != "demo",
                )
                .count()
            )
            run_counts[user.id] = count

        participants = []
        for user in users:
            cu = (
                self.db.query(CourseUser)
                .filter(CourseUser.user_id == user.id, CourseUser.course_id == self.course.id)
                .first()
            )
            pace = cu.pace if cu else "normal"
            info = self._build_participant_info(user.id, pace)
            info.course_run_count = run_counts.get(user.id, 0)

            # Compute new run-overview metrics (Requirements 1-4)
            info.total_failed_sittings = self._count_total_failed_sittings(user.id)

            next_test = self._find_next_test(user.id)
            if next_test is not None:
                info.next_test_number = next_test.running_number
                info.open_failures = self._count_failed_sittings_for_test(
                    user.id, next_test.id
                )
            else:
                info.next_test_number = None
                info.open_failures = None  # No next test — passed everything

            info.days_since_last_attended = self._days_since_last_attended(user.id)
            info.has_future_registration = self._has_future_registration(user.id)

            participants.append(info)

        return participants
