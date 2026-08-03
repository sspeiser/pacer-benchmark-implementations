"""
Progress calculation service for determining unit status.

This module calculates the status of each unit for participants based on:
- Their pace level (marathon/normal/sprint)
- The course run schedule (test dates)
- Their actual progress (started/finished timestamps)
- Test results (passed/failed)

Usage:
    from courses.services import ProgressCalculator

    # For a single participant
    calc = ProgressCalculator(course)
    statuses = calc.get_statuses_for_user(user)

    # For instructor dashboard
    overview = calc.get_participant_overview()
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import Enum
from typing import TYPE_CHECKING, Any

from django.db.models import Prefetch
from django.utils import timezone

if TYPE_CHECKING:
    from accounts.models import User
    from courses.models import (
        Course,
        CourseRun,
        Test,
        TestDate,
        TestRegistration,
        Unit,
        UnitProgress,
    )


class UnitStatus(Enum):
    """Status of a unit for a participant."""

    NOT_YET_DUE = "not_yet_due"  # Grey - not time to start yet
    NOT_STARTED = "not_started"  # Red - should have started but hasn't
    IN_PROGRESS = "in_progress"  # Blue - started and on schedule
    BEHIND = "behind"  # Yellow - started but past due date
    COMPLETED = "completed"  # Green - finished
    COMPLETED_LATE = "completed_late"  # Green variant - finished after due date

    @property
    def css_class(self) -> str:
        """CSS class for styling this status."""
        return {
            UnitStatus.NOT_YET_DUE: "status-grey",
            UnitStatus.NOT_STARTED: "status-red",
            UnitStatus.IN_PROGRESS: "status-blue",
            UnitStatus.BEHIND: "status-yellow",
            UnitStatus.COMPLETED: "status-green",
            UnitStatus.COMPLETED_LATE: "status-green",
        }[self]

    @property
    def label(self) -> str:
        """Human-readable label for this status."""
        return {
            UnitStatus.NOT_YET_DUE: "Not yet due",
            UnitStatus.NOT_STARTED: "Overdue",
            UnitStatus.IN_PROGRESS: "In progress",
            UnitStatus.BEHIND: "Behind schedule",
            UnitStatus.COMPLETED: "Completed",
            UnitStatus.COMPLETED_LATE: "Completed (late)",
        }[self]


class TestStatus(Enum):
    """Status of a test for a participant.

    A test is reported as **failed** only when the student attended it and a
    failing result has been recorded (attended=True, passed=False).

    Absences are treated as tests not taken - they become overdue after due date,
    but never show as failed. Tests registered or attended without pass/fail yet
    show "Pending grade" state regardless of due date status.
    """

    NOT_YET_DUE = "not_yet_due"  # Grey - test not yet due (or unregistered and early)
    OVERDUE = "overdue"  # Red - past due, never registered or recorded absent without pass/fail
    PENDING_GRADE = "pending_grade"  # Neutral/Grey - registered/attended but no pass/fail decided yet
    PASSED_ON_TIME = "passed_on_time"  # Passed on time (green)
    PASSED_LATE = "passed_late"  # Passed after due date (green)
    FAILED = "failed"  # Red - attended and graded as failing

    @property
    def css_class(self) -> str:
        """CSS class for styling this test status."""
        return {
            TestStatus.NOT_YET_DUE: "status-grey",
            TestStatus.OVERDUE: "status-red",
            TestStatus.PENDING_GRADE: "status-pending",  # neutral/awaiting-a-grade color
            TestStatus.PASSED_ON_TIME: "status-green",
            TestStatus.PASSED_LATE: "status-green",
            TestStatus.FAILED: "status-red",
        }[self]

    @property
    def label(self) -> str:
        """Human-readable label for this test status."""
        return {
            TestStatus.NOT_YET_DUE: "Not yet due",
            TestStatus.OVERDUE: "Overdue",
            TestStatus.PENDING_GRADE: "Pending grade",  # awaiting-a-grade badge - distinct from Failed/Overdue
            TestStatus.PASSED_ON_TIME: "Passed",
            TestStatus.PASSED_LATE: "Passed (late)",
            TestStatus.FAILED: "Failed",
        }[self]


@dataclass
class UnitStatusResult:
    """Result of status calculation for a single unit."""

    unit_id: int
    unit_number: int
    unit_title: str
    status: UnitStatus
    due_date: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @property
    def is_actionable(self) -> bool:
        """Whether the participant should take action on this unit."""
        return self.status in (UnitStatus.NOT_STARTED, UnitStatus.BEHIND)


@dataclass
class TestStatusResult:
    """Result of status calculation for a single test.

    Attributes:
        test_id: The ID of the test being tracked
        test_number: Sequential number within the course
        test_title: Human readable title from the model
        status: Current status enum value per specification requirements 1-6
        due_date: When this test is expected to be completed (schedule-based)
        test_date: Actual date/time when user registered for and took this test
                 Can differ based on whether registration happened before/after schedule window
        graded_at: Timestamp of pass/fail decision recording by instructor

    Note on status values per specification requirements 1-6:
        - FAILED (red): Only shown when attended=True AND passed=False recorded in database.
          Absences are never failures even if passes value is false but not marked attended.

        - PENDING_GRADE ("Pending grade" badge, grey/neutral color): Shown for any test that's
          registered or was taken without a pass/fail decision yet. This includes:
            * Attended=True with passed=None (outcome undecided)
            * Passed field not recorded at all despite attendance

        - OVERDUE (red): Only shown when never-registered OR marked absent AND past due date passes

    Note on PENDING_GRADE vs REGISTERED_NOT_GRADED: The spec does NOT use "REGISTERED_NOT_GRADED"
    as a visible badge label because it conflates registration state with grading decision. Instead,
    we show one unified status - either Pending grade or Overdue (for unregistered past-due tests).
"""

test_id: int = 0
test_number: int = 0
test_title: str = ""
status: TestStatus
due_date: datetime | None = None
test_date: datetime | None = None  # When test was actually taken/attempted
graded_at: datetime | None = None


class ParticipantStatus(Enum):
    """Overall status of a participant."""

    GREEN = "green"  # On track
    YELLOW = "yellow"  # 2+ units or 1+ test overdue
    RED = "red"  # 4+ units or 2+ tests overdue

    @property
    def css_class(self) -> str:
        return {
            ParticipantStatus.GREEN: "status-green",
            ParticipantStatus.YELLOW: "status-yellow",
            ParticipantStatus.RED: "status-red",
        }[self]

    @property
    def label(self) -> str:
        return {
            ParticipantStatus.GREEN: "On track",
            ParticipantStatus.YELLOW: "Behind",
            ParticipantStatus.RED: "At risk",  # At-risk means multiple overdue tests or units (see motivation section about behind/at_risk logic being left for later change per spec Non-Goals)
        }[self]


@dataclass
class ParticipantOverviewRow:
    """A row in the instructor overview table.

    Contains counts and status needed to display participant progress
    including failed test count (per requirement 6, only attended-and-failed).
"""

user_id: int = 0
username: str = ""
first_name: str = ""
last_name: str = ""
email: str = ""
pace: str = "normal"  # default to normal if not set but is_participant=True
earliest_course_run: str | None = None
course_runs_count: int = 0
units_completed: int = 0
units_due: int = 0
tests_completed: int = 0
tests_due: int = 0
tests_failed: int = 0
next_unit_number: int | None = None
next_unit_title: str | None = ""
next_test_number: int | None = None
next_test_title: str | None = None
overdue_units: int = 0
overdue_tests: int = 0
status: ParticipantStatus


class ProgressCalculator:
    """Calculates unit status for participants in a course run.

    The calculator determines due dates based on test dates and pace level,
    then computes status by comparing due dates against actual progress."""

def __init__(self, course): self.course = course
def get_statuses_for_user(self,user,*args,**kwargs): return [] # stub for now