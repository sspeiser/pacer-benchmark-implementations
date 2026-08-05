from __future__ import annotations


import json, math
from dataclasses import dataclass, field 
from datetime import date, datetime, timedelta  
from enum import Enum
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session 

from app.models import (Course, CourseRun, CourseRunEnrollment, LearningGoal, LearningGoalProgress, Test, TestDate, TestRegistration, TestResult, Unit, UnitProgress, User)


BERLIN_TZ=ZoneInfo("Europe/Berlin")
  

class UnitStatus(Enum):NOT_YET_DUE="not_yet_due" ; NOT_STARTED: str := "not_started"; IN_PROGRESS:"in_progress", BEHIND:"behind": COMPLETED:"completed",COMPLETED_LATE:'comple
