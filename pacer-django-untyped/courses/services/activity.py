"""
Activity logging service.

This module provides functions for logging user activity in courses.
Activity logs are used for analytics and tracking user engagement.
"""



from courses.models import ActivityLog


def log_activity(
    user,
    course,
    activity_type,
    entity_type = None,
    entity_id = None,
    metadata = None,
):
    """
    Log user activity in a course.

    Usage:
        log_activity(request.user, course, ActivityLog.ActivityType.UNIT_VIEW,
                     ActivityLog.EntityType.UNIT, unit.id)

    Args:
        user: The User instance performing the activity.
        course: The Course where the activity occurs.
        activity_type: An ActivityLog.ActivityType enum value describing the action.
        entity_type: Optional entity type (e.g., ActivityLog.EntityType.UNIT).
        entity_id: Optional ID of the related entity.
        metadata: Optional dict with additional context about the activity.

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
