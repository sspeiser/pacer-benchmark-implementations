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
- get_next_unpassed_test: A participant's next not-yet-passed test
- next_unpassed_test_map: Batched lookup of next not-yet-passed tests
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
from .registrations import get_next_unpassed_test, next_unpassed_test_map

__all__ = [
    "ParticipantOverviewRow",
    "ParticipantStatus",
    "ProgressCalculator",
    "TestStatus",
    "TestStatusResult",
    "UnitStatus",
    "UnitStatusResult",
    "get_next_unpassed_test",
    "log_activity",
    "next_unpassed_test_map",
]
