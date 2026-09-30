"""
Service layer for course business logic.

This module exports the main service functions and classes:
- log_activity: Log user activity in a course
- next_unpassed_test: Find a user's next unpassed test in a course
- ProgressCalculator: Calculate unit and test status for participants
- UnitStatus: Enum of possible unit statuses
- UnitStatusResult: Dataclass with unit status information
- TestStatus: Enum of possible test statuses
- TestStatusResult: Dataclass with test status information
- ParticipantStatus: Enum of overall participant status
- ParticipantOverviewRow: Dataclass for instructor overview table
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
from .test_registration import next_unpassed_test

__all__ = [
    "ParticipantOverviewRow",
    "ParticipantStatus",
    "ProgressCalculator",
    "TestStatus",
    "TestStatusResult",
    "UnitStatus",
    "UnitStatusResult",
    "log_activity",
    "next_unpassed_test",
]
