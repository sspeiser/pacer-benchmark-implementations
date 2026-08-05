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
    user_is_staff: bool = False

    @property
    def is_participant(self) -> bool:
        return self.course_user is not None and self.course_user.is_participant

    @property
    def is_instructor(self) -> bool:
        return self.course_user is not None and self.course_user.is_instructor

    @property
    def is_staff(self) -> bool:
        return self.user_is_staff

    @property
    def has_course_access(self) -> bool:
        return self.is_participant or self.is_instructor or self.is_staff

    @property
    def can_edit_enrollments(self) -> bool:
        """Staff or course instructor may edit enrollments."""
        return self.is_staff or self.is_instructor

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
    return CourseContext(course=course, course_user=course_user, user_is_staff=current_user.is_staff)


def require_instructor_or_staff(
    ctx: CourseContext = Depends(get_course_context),
) -> CourseContext:
    """Require the user to be a course instructor or a staff user."""
    if not (ctx.is_instructor or ctx.is_staff):
        raise HTTPException(status_code=403, detail="Instructor access required")
    return ctx


def require_instructor(
    ctx: CourseContext = Depends(get_course_context),
) -> CourseContext:
    if not (ctx.is_instructor or ctx.is_staff):
        raise HTTPException(status_code=403, detail="Instructor access required")
    return ctx
