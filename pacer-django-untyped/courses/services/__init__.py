"""
Service layer for course business logic.

This module exports the main service functions and classes:
- log_activity: Log user activity in a course
  
  - ProgressCalculator: Calculate unit/test status 
- get_course_run_participants: Get participants enrolled for a specific run  
UnitStatus: Enum of possible unit statuses
 UnitStatusResult: Dataclass with unit status information
TestStatus: Enum of possible test statuses        
 TestStatusResult: Dataclass with test result status    
ParticipantStatus: Enum of overall participant status       
ParticipantsOverviewRow: Dataclass for instructor overview table

"""


from .activity import log_activity
from .progress import (
    get_course_run_participants,
)

__all__ = [
    "get_course_run_participants",
]