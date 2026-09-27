"""
Service layer for course business logic.

This module exports the main service functions and classes:
- log_activity: Log user activity in a course
- ProgressCalculator: Calculate unit and test status for participants
- UnitStatus: Enum of possible unit statuses
- UnitStatusResult: Dataclass for unit status information
- TestStatus: Enum of possible test statuses
- TestStatusResult: Dataclass for test status information
- ParticipantStatus: Enum of overall participant status
- ParticipantOverviewRow: Dataclass for instructor overview table
- next_not_passed_test: Resolve a participant's next not-yet-passed test
"""

from __future__ import annotations

from .activity import log_activity
from .progress import (
    ParticipantOverviewRow,
    ParticipantStatus,
    ProgressCalculator,
    TestStatus,
    TestStatusResult,
    UnitStatus,
    UnitStatusResult,
)
from .registrations import next_not_passed_test

__all__ = [
    "ParticipantOverviewRow",
    "ParticipantStatus",
    "ProgressCalculator",
    "TestStatus",
    "TestStatusResult",
    "UnitStatus",
    "UnitStatusResult",
    "log_activity",
    "next_not_passed_test",
]
