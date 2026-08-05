"""
Activity logging service.

This module provides functions for logging user activity in courses.
Activity logs are used for analytics and tracking user engagement.
"""


from typing import Any

from django.contrib.auth.models import User as DjangoUser

from courses.models import ActivityLog, Course


def log_activity(
    user: DjangoUser,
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
        user: The user performing the action.
        course: The course where the action took place.
        activity_type: One of ActivityLog.ActivityType values.
        entity_type: Optional entity type (e.g., Unit, Material).
        entity_id: Optional ID of the related entity.
        metadata: Optional additional data in JSON format.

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
