from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import ActivityLog


def log_activity(
    db: Session,
    user_id: int,
    course_id: int,
    activity_type: str,
    entity_type: str = "",
    entity_id: int | None = None,
    metadata: str | None = None,
) -> None:
    """Log a user activity to the activity_log table."""
    entry = ActivityLog(
        user_id=user_id,
        course_id=course_id,
        activity_type=activity_type,
        entity_type=entity_type,
        entity_id=entity_id,
        extra_data=metadata,
    )
    db.add(entry)
    db.commit()
