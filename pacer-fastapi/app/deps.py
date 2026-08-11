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


def can_manage_course(user: User, ctx: CourseContext) -> bool:
    """Whether the user may create/edit course runs and change enrollments:
    any instructor of the course, or any staff user of the application."""
    return ctx.is_instructor or user.is_staff


def require_instructor(
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
) -> CourseContext:
    # Staff users count as course managers for the whole instructor section.
    if not can_manage_course(current_user, ctx):
        raise HTTPException(status_code=403, detail="Instructor access required")
    return ctx


def require_course_viewer(
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
) -> CourseContext:
    """Gate for pages a participant may open but not act on: anyone with
    course access may view, as may any staff user."""
    if not (ctx.has_course_access or current_user.is_staff):
        raise HTTPException(status_code=403, detail="Course access required")
    return ctx
