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
    compute_next_test_summary,
    next_not_yet_passed_test,
    next_not_yet_passed_tests_for_users,
)

__all__ = [
    "ParticipantOverviewRow",
    "ParticipantStatus",
    "ProgressCalculator",
    "TestStatus",
    "TestStatusResult",
    "UnitStatus",
    "UnitStatusResult",
    "compute_next_test_summary",
    "log_activity",
    "next_not_yet_passed_test",
    "next_not_yet_passed_tests_for_users",
]
