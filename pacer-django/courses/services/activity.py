"""
Activity logging service.

This module provides functions for logging user activity in courses.
Activity logs are used for analytics and tracking user engagement.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from courses.models import ActivityLog

if TYPE_CHECKING:
    from accounts.models import User
    from courses.models import Course


def log_activity(
    user: User,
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
        user: The user performing the action
        course: The course context
        activity_type: ActivityLog.ActivityType choice
        entity_type: Optional ActivityLog.EntityType choice
        entity_id: Optional ID of the entity being acted upon
        metadata: Optional dict with extra data (stored as JSON)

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
