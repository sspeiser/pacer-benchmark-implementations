"""
Service layer for course business logic.

This module exports the main service functions and classes:
- log_activity: Log user activity in a course
- ProgressCalculator: Calculate unit and test status for participants
- UnitStatus: Enum of possible unit statuses
- UnitStatusResult: Dataclass with unit status information
- TestStatus: Enum of possible test statuses
- TestStatusResult: Dataclass with test status information
- ParticipantStatus: Enum of overall participant status
- ParticipantOverviewRow: Dataclass for instructor overview table
- NextTestSummaryRow: Dataclass for the run overview's next-test summary table
"""

from __future__ import annotations

from .activity import log_activity
from .progress import (
    NextTestSummaryRow,
    ParticipantOverviewRow,
    ParticipantStatus,
    ProgressCalculator,
    TestStatus,
    TestStatusResult,
    UnitStatus,
    UnitStatusResult,
)
from .registrations import get_next_not_yet_passed_tests

__all__ = [
    "NextTestSummaryRow",
    "ParticipantOverviewRow",
    "ParticipantStatus",
    "ProgressCalculator",
    "TestStatus",
    "TestStatusResult",
    "UnitStatus",
    "UnitStatusResult",
    "get_next_not_yet_passed_tests",
    "log_activity",
]
