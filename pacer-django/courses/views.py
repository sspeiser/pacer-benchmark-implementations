"""
Participant views for course interaction.

This module contains views for participants to:
- Browse and access courses
- View and progress through units
- Register for and take tests
- Track their learning progress
"""

from __future__ import annotations

import html
from typing import TYPE_CHECKING, Any

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Prefetch, Q
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .decorators import with_course_context
from .models import (
    ActivityLog,
    Course,
    CourseAccessRequest,
    CourseRun,
    CourseRunEnrollment,
    LearningGoal,
    LearningGoalProgress,
    Material,
    Test,
    TestDate,
    TestRegistration,
    Unit,
    UnitProgress,
)
from .services import ProgressCalculator, log_activity

if TYPE_CHECKING:
    from .context import CourseContext


def _enroll_action_not_allowed(request: HttpRequest, ctx: Any | None = None):
    """Display enrollment-not-allowed error and redirect back.

    Used when a participant tries to perform an instructor-only action like
    enrolling/moving/removing participants from course runs or creating/editing
    course runs. Shows the message "Only instructors can change enrollments." on
    arrival (not after a failed attempt).

    Args:
        request: Django HttpRequest with messages framework available
        ctx: Context object providing course and user information if needed for redirects

    Returns:
        HttpResponse rendering error page or redirecting back to tests/course run overview
    """
    # Redirect to the appropriate "view" pages based on context, displaying message first
