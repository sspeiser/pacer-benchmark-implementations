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


import math
from datetime import datetime, time, timedelta
from enum import Enum

from django.db.models import Prefetch
from django.utils import timezone



class UnitStatus(Enum):
    """Status of a unit for a participant."""

    NOT_YET_DUE = "not_yet_due"  # Grey - not time to start yet
    NOT_STARTED = "not_started"  # Red - should have started but hasn't
    IN_PROGRESS = "in_progress"  # Blue - started and on schedule
    BEHIND = "behind"  # Yellow - started but past due date
    COMPLETED = "completed"  # Green - finished
    COMPLETED_LATE = "completed_late"  # Green variant - finished after due date

    @property
    def css_class(self):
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
    def label(self):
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
    """Status of a test for a participant."""

    NOT_YET_DUE = "not_yet_due"  # Grey - test not yet due
    OVERDUE = "overdue"  # Red - test is due but not taken
    REGISTERED_NOT_GRADED = "registered_not_graded"  # Registered, waiting for grade
    PASSED_ON_TIME = "passed_on_time"  # Passed on time (green)
    PASSED_LATE = "passed_late"  # Passed but late (green)
    FAILED = "failed"  # Failed (red)

    @property
    def css_class(self):
        """CSS class for styling this test status."""
        return {
            TestStatus.NOT_YET_DUE: "status-grey",
            TestStatus.OVERDUE: "status-red",
            TestStatus.REGISTERED_NOT_GRADED: "status-pending",
            TestStatus.PASSED_ON_TIME: "status-green",
            TestStatus.PASSED_LATE: "status-green",
            TestStatus.FAILED: "status-red",
        }[self]

    @property
    def label(self):
        """Human-readable label for this test status."""
        return {
            TestStatus.NOT_YET_DUE: "Not yet due",
            TestStatus.OVERDUE: "Overdue",
            TestStatus.REGISTERED_NOT_GRADED: "Pending grade",
            TestStatus.PASSED_ON_TIME: "Passed",
            TestStatus.PASSED_LATE: "Passed (late)",
            TestStatus.FAILED: "Failed",
        }[self]



class UnitStatusResult:
    """Result of status calculation for a single unit."""

    def __init__(self, unit_id, unit_number, unit_title, status, due_date=None, started_at=None, finished_at=None):
        self.unit_id = unit_id
        self.unit_number = unit_number
        self.unit_title = unit_title
        self.status = status
        self.due_date = due_date
        self.started_at = started_at
        self.finished_at = finished_at

    @property
    def is_actionable(self):
        """Whether the participant should take action on this unit."""
        return self.status in (UnitStatus.NOT_STARTED, UnitStatus.BEHIND)



class TestStatusResult:
    """Result of status calculation for a single test."""

    def __init__(self, test_id, test_number, test_title, status, due_date=None, test_date=None, graded_at=None):
        self.test_id = test_id
        self.test_number = test_number
        self.test_title = test_title
        self.status = status
        self.due_date = due_date
        self.test_date = test_date  # When test was actually taken
        self.graded_at = graded_at



class ParticipantStatus(Enum):
    """Overall status of a participant."""

    GREEN = "green"  # On track
    YELLOW = "yellow"  # 2+ units or 1+ test overdue
    RED = "red"  # 4+ units or 2+ tests overdue

    @property
    def css_class(self):
        return {
            ParticipantStatus.GREEN: "status-green",
            ParticipantStatus.YELLOW: "status-yellow",
            ParticipantStatus.RED: "status-red",
        }[self]

    @property
    def label(self):
        return {
            ParticipantStatus.GREEN: "On track",
            ParticipantStatus.YELLOW: "Behind",
            ParticipantStatus.RED: "At risk",
        }[self]



class ParticipantOverviewRowWithMetrics(ParticipantOverviewRow):
    """A row in the run overview table with additional metrics.

    Extends ParticipantOverviewRow to include per-student metrics computed over their
    whole course history: total test failures, open failures (failed sittings of next
    test only), days since last attended test, registered ahead flag. The spec removes
    next_unit and next_test columns from the view but keeps them in data for backwards compatibility.

    For tests_failed column heading this means "total failed sittings across all tests",
    not distinct tests with latest failure - so we use a different internal field name: total_tests_failed_computed"""


class ParticipantOverviewRow(ParticipantOverviewRowWithMetrics):
    """A row in the instructor overview table."""

    def __init__(self, *args, **kwargs):
        self.user_id = kwargs.get("user_id")
        self.username = kwargs["username"]
        self.first_name = kwargs.get("first_name", "") or ""
        self.last_name = kwargs.get("last_name", "") or ""
        self.email = kwargs["email"]
        self.pace = kwargs["pace"] if "pace" in kwargs else ("normal")

    @property