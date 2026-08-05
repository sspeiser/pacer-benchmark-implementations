from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.auth import get_session_user_id
from app.database import get_db
from app.models import Course, CourseUser, User


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user_id = get_session_user_id(request)
    if not user_id:
        raise HTTPException(status_code=302, headers={"Location": "/accounts/login"})
    user = db.get(User, user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=302, headers={"Location": "/accounts/login"})
    return user


@dataclass
class CourseContext:
    course: Course
    course_user: CourseUser | None

    @property
    def is_participant(self) -> bool:
        return self.course_user is not None and self.course_user.is_participant

    @property
    def is_instructor(self) -> bool:
        return self.course_user is not None and self.course_user.is_instructor

    @property
    def has_course_access(self) -> bool:
        return self.is_participant or self.is_instructor

    @property
    def pace(self) -> str:
        return self.course_user.pace if self.course_user else "normal"


def get_course_context(
    slug: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CourseContext:
    course = db.query(Course).filter(Course.slug == slug).first()
    if not course:
        raise HTTPException(status_code=404, detail="Course not found")

    course_user = (
        db.query(CourseUser)
        .filter(CourseUser.user_id == current_user.id, CourseUser.course_id == course.id)
        .first()
    )
    return CourseContext(course=course, course_user=course_user)


def can_manage(course_user: CourseUser | None, current_user: User) -> bool:
    """Return True if the user is a course instructor or a staff user."""
    if current_user.is_staff:
        return True
    return course_user is not None and course_user.is_instructor


def require_instructor(
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
) -> CourseContext:
    if not can_manage(ctx.course_user, current_user):
        raise HTTPException(status_code=403, detail="Instructor access required")
    return ctx


def require_instructor_or_show_message(
    slug: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CourseContext:
    """Like get_course_context but exposes can_manage on the context for templates."""
    ctx = get_course_context(slug, request, db, current_user)
    # Attach can_manage flag so templates can conditionally show controls
    ctx._can_manage = can_manage(ctx.course_user, current_user)  # type: ignore[attr-defined]
    return ctx
