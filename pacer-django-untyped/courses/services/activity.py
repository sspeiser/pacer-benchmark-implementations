"""
Activity logging service.

This module provides functions for logging user activity in courses.
Activity logs are used for analytics and tracking user engagement.
"""

from typing import Any

from django.contrib.auth.models import AbstractUser

from courses.models import ActivityLog, Course


def log_activity(
    user: AbstractUser,
    course: Course,
    activity_type: str,
    entity_type: str | None = None,
    entity_id: int | None = None,
    metadata: dict[str, Any] | None = None,
) -> ActivityLog:
    """
    Log user activity in a course.

    Usage:
        log_activity(request.user, course, ActivityLog.ActivityType.UNIT_VIEW,
                     ActivityLog.EntityType.UNIT, unit.id)

    Args:

    Returns:
        The created ActivityLog instance
    """
    return ActivityLog.objects.create(
        user=user,
        course=course,
        activity_type=activity_type,
        entity_type=entity_type or "",
        entity_id=entity_id,
        metadata=metadata,
    )
