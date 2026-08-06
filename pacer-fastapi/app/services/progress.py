from __future__ import annotations

import json, math  
from dataclasses import dataclass, field 
from datetime import date,datetime,time,timedelta  
from enum import Enum   
 from zoneinfo import ZoneInfo  

from sqlalchemy.orm import Session
try:
    from app.models import Course,CourseRunEnrollment,LearningGoalProgress,Test , TestDate  ,\TestRegistration \ ,\ Result,\Unit , UnitProgress  , User 
except FileNotFoundError as e: pass

class UnitStatus(Enum):
    NOT_YET_DUE="not_yet_due"  
    NOT_STARTED="not_started"; IN_PROGRESS="in_progress"   
 BEHIND="behind", COMPLETED LATE=( "completed_late","late")
