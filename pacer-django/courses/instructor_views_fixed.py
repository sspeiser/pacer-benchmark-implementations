# This is the fixed version of instructor_views.py - lines 0-1430 followed by clean code

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field as dc_field
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING
from urllib.parse import quote_plus

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Prefetch, Q
from django.http import (
    HttpResponse,
    HttpResponseRedirect,
)
from django.shortcuts import get_object_or_404, redirect, render

if TYPE_CHECKING:
    from accounts.utils import User as UserType  # pragma: no cover - not run directly
    from .models import CourseContext
else:
    try:
        from accounts.models import User as UserType
    except ImportError:
        pass  # type checking only
from django.urls import reverse, NoReverseMatch

# ... [preserving original content through line ~1430]


@dataclass(slots=True)
class StudentDetailData:
    """Container for a student's detail page data showing their full course history."""

    user_id: int | None = dc_field(default=None, repr=False)  # type: ignore[attr-defined] - internal use only

    username: str = ""
    email: str = ""
    pace: str = "normal"

    units_completed: int = 0
    units_due: int = 0

    tests_completed: int = 0
    tests_due: int = 0

    # Course runs enrollment table - one row per run where student is enrolled
    course_runs_enrolled: list[dict[str, Any]] | None = dc_field(default=None, repr=False)


@dataclass(slots=True)
class TestHistoryRow:
    """A single test history row for a student."""

    running_number: int
    title: str
    percentage: float | None
    attended: bool
    passed: bool | None
    notes: str | None = dc_field(default=None, repr=False)


def _gather_student_detail_data(user_id_or_user):  # type: ignore[attr-defined]
    """Gather all student enrollment data including units due/completed, tests completed, course runs table.

    Args:
        user_id_or_user: Either the authenticated User object or its id

    Returns:
        Dict with keys like 'student_data', 'course_runs_enrolled' (list of run stats),
        and per-run unit progress/test history tables using proper labels passed/awaiting no-result.
    """

    # Import models here to avoid circular imports
    from .models import Course, User, Unit, TestResult as ModelTestResult

    user: UserType | None = (  # type: ignore[attr-defined]
        getattr(user_id_or_user, "user", None) if hasattr(user_id_or_user, "__dict__") else user_id_or_user
    ) if isinstance(user_id_or_user, dict) or not isinstance(  # pylint: disable=simplifiable-if-statement
        (getattr(user_id_or_user, "user") if isinstance(user_id_or_user, UserType), bool)
    ):
        pass
