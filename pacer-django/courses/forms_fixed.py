"""Forms for the courses app."""

from __future__ import annotations

from datetime import date, time
from typing import Any, List, Optional

from django.db import models  # Added - needed for TextChoices and CourseRun model reference
from django.contrib.auth.models import User as AccountUser
from accounts.models import User
