"""Run-level views for instructor-scoped pages (spec 003).

These views manage course runs and show participants enrolled in specific runs.
All require instructor role via @with_course_context(require_instructor=True).
"""


import csv
from datetime import timedelta, timezone as django_timezone
from typing import Any, Optional, List, Dict

from courses.models import TestResult


def pace_to_num(pace: str) -> int:
    """Convert pace name to number of required runs per spec constants."""
    return {
        "sprint": 1,
        "normal": 2,
        "marathon": 3,
    }.get(str(pace).lower(), 2)


def _build_single_run_schedule(run):
    """Build unit and test due dates for THIS SPECIFIC RUN only."""
