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


class ProgressCalculator:
    def __init__(self, db: Session, course: Course) -> None:
        self.db = db
        self.course = course

    def _build_schedule(self, pace: str, runs: list[CourseRun]) -> dict[int, datetime]:
        """Build schedule for unit due dates based on pace and enrolled runs."""
        num_required = {
            "sprint": self.course.sprint_course_runs,
            "normal": self.course.normal_course_runs,
            "marathon": self.course.marathon_course_runs,
        }.get(pace, self.course.normal_course_runs)

        active_runs = runs[:num_required]
        overall_week_sundays: list[date] = []

        for run in active_runs:
            try:
                excluded_set: set[int] = set(json.loads(run.excluded_weeks))
            except (json.JSONDecodeError, TypeError):
                excluded_set = set()

            run_start = run.start_date
            week_start = run_start - timedelta(days=run_start.weekday())

            week_index = 0
            for _ in range(run.weeks + len(excluded_set) + 5):
                if len(overall_week_sundays) >= num_required * 52:
                    break
                week_index += 1
                if week_index in excluded_set:
                    week_start += timedelta(weeks=1)
                    continue
                sunday = week_start + timedelta(days=6)
                overall_week_sundays.append(sunday)
                week_start += timedelta(weeks=1)
                if week_index >= run.weeks:
                    break

        if len(active_runs) < num_required and runs:
            first_run = runs[0]
            try:
                excluded = set(json.loads(first_run.excluded_weeks))
            except (json.JSONDecodeError, TypeError):
                excluded = set()
            phantom_per_run = first_run.weeks - len(excluded)
            phantom_runs_needed = num_required - len(active_runs)

            if overall_week_sundays:
                last_sunday = overall_week_sundays[-1]
            else:
                last_sunday = date.today()

            for _ in range(phantom_runs_needed * phantom_per_run):
                last_sunday += timedelta(weeks=1)
                overall_week_sundays.append(last_sunday)

        projected_total = len(overall_week_sundays)
        if not projected_total:
            return {}

        units = self.course.units
        n = len(units)
        if n == 0:
            return {}

        schedule: dict[int, datetime] = {}
        for i, unit in enumerate(units):
            due_week = math.ceil((i + 1) * projected_total / n) if pace == "marathon" else (math.floor(i * projected_total / n) + 1)
            due_week = min(due_week, len(overall_week_sundays))
            if due_week < 1:
                due_week = 1

            sunday = overall_week_sundays[due_week - 1]
            due_dt = datetime(sunday.year, sunday.month, sunday.day, 23, 59, 59, tzinfo=BERLIN_TZ)
            schedule[unit.id] = due_dt

        return schedule

    def _calculate_unit_status(
        self, progress: UnitProgress | None, due_date: datetime | None, now: datetime,
    ) -> UnitStatus:
        if progress and progress.finished_at:
            finished = progress.finished_at
            if finished.tzinfo is None:
                finished = finished.replace(tzinfo=BERLIN_TZ)
            return UnitStatus.COMPLETED_LATE if due_date and finished > due_date else UnitStatus.COMPLETED
        if progress and progress.started_at:
            return UnitStatus.BEHIND if due_date and now > due_date else UnitStatus.IN_PROGRESS
        return UnitStatus.NOT_YET_DUE if not due_date or now < due_date else UnitStatus.NOT_STARTED

    def _calculate_test_status(
        self, test: Test, due_date: datetime | None, registration: TestRegistration | None, result: TestResult | None, now: datetime,
    ) -> TestStatus:
        if result and result.passed:
            return (TestStatus.PASSED_LATE if due_date and registration and registration.test_date.scheduled_at > due_date else TestStatus.PASSED_ON_TIME)
        elif not result:
            # no result yet - registered or overdue/behind
            pass

    def get_unit_progress_for_user(self, user_id: int) -> list[UnitInfo]: