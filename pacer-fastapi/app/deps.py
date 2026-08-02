from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.auth import get_session_user_id
from app.database import get_db
from app.models import Course, CourseRun, CourseUser, User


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
    current_user: User = Depends(get_current_user),
) -> CourseContext:
    # Any instructor of the course, or any staff user, may manage the course
    # (see Non-Goals: staff may create or edit any run of the course).
    if not (ctx.is_instructor or current_user.is_staff):
        raise HTTPException(status_code=403, detail="Instructor access required")
    return ctx


def can_manage_enrollments(ctx: CourseContext, current_user: User) -> bool:
    """Whether the user may create or edit course runs and change enrollments.

    Any instructor of the course, or any staff user, may act on any run of the
    course (R11). There is no per-run access control: the assigned-instructor
    attribute only scopes the default menu and list view, not run-scoped rights.
    """
    return ctx.is_instructor or current_user.is_staff


def get_assigned_runs(db: Session, course: Course, user: User) -> list[CourseRun]:
    """Active course runs the given user is the assigned instructor of.

    Used to build the per-run entries in the instructor menu.
    """
    return (
        db.query(CourseRun)
        .filter(
            CourseRun.course_id == course.id,
            CourseRun.instructor_id == user.id,
            CourseRun.status == "active",
        )
        .order_by(CourseRun.start_date, CourseRun.id)
        .all()
    )
