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
- next_not_passed_test: Participant's next not-yet-passed test
- next_not_passed_tests_by_user: Batched next not-yet-passed test lookup
- register_walk_in: Register a walk-in participant for a test date
- move_registration: Re-point a registration to a different test
"""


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
from .registrations import (
    move_registration,
    next_not_passed_test,
    next_not_passed_tests_by_user,
    register_walk_in,
)

__all__ = [
    "ParticipantOverviewRow",
    "ParticipantStatus",
    "ProgressCalculator",
    "TestStatus",
    "TestStatusResult",
    "UnitStatus",
    "UnitStatusResult",
    "log_activity",
    "move_registration",
    "next_not_passed_test",
    "next_not_passed_tests_by_user",
    "register_walk_in",
]
