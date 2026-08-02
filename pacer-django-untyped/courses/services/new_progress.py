"""Progress calculation service for determining unit status... (same as original)
This module calculates the status of each unit for participants based on:
- Their pace level (marathon/normal/sprint)
The course run schedule (test dates)
Their actual progress (started/finished timestamps)
Test results (passed/failed)

Usage:from courses.services import ProgressCalculator# For a single participantcalc = ProgressCalculator(course)statuses = calc.get_statuses_for_user(user)# For instructor dashboardoverview = calc.get_participant_overview()
"""


import math
from datetime import datetime, time, timedelta
from enum import Enum
from django.db.models import Prefetch
from django.utils import timezone


class UnitStatus(Enum):... (rest of original unchanged)
