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


def is_run_manager(user: User, course_id: int, db: Session) -> bool:
    """Check if user can manage runs/enrollments: staff or course instructor."""
    # Staff users have full access
    if user.is_staff:
        return True
    # Check if user is an instructor of this course
    course_user = (
        db.query(CourseUser)
        .filter(CourseUser.user_id == user.id, CourseUser.course_id == course_id)
        .first()
    )
    return course_user is not None and course_user.is_instructor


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
) -> CourseContext:
    if not ctx.is_instructor:
        raise HTTPException(status_code=403, detail="Instructor access required")
    return ctx


def require_run_manager(
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CourseContext:
    """Require instructor of the course OR staff user to manage runs/enrollments."""
    if not is_run_manager(current_user, ctx.course.id, db):
        raise HTTPException(status_code=403, detail="Instructor access required")
    return ctx
