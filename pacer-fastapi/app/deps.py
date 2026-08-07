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


def require_instructor(
    ctx: CourseContext = Depends(get_course_context),
    request: Request = Depends(),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CourseContext:
    """Require the user to be an instructor of this course or a staff user."""
    if ctx.is_instructor:
        return ctx
    # Staff users without a specific course role also get access.
    user = db.get(User, current_user.id)
    if user and user.is_staff:
        return ctx
    raise HTTPException(status_code=403, detail="Instructor access required")


def is_instructor_or_staff(
    ctx: CourseContext,
    db: Session,
    current_user_id: int,
) -> bool:
    """Check if the current user can mutate enrollments."""
    if ctx.is_instructor:
        return True
    # Staff check.
    user = db.get(User, current_user_id)
    return user is not None and user.is_staff
