from __future__ import annotations

from dataclasses import dataclass, field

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
    current_user: User | None = None
    instructor_active_runs: list[CourseRun] = field(default_factory=list)

    @property
    def is_participant(self) -> bool:
        return self.course_user is not None and self.course_user.is_participant

    @property
    def is_instructor(self) -> bool:
        return self.course_user is not None and self.course_user.is_instructor

    @property
    def is_staff(self) -> bool:
        return self.current_user is not None and self.current_user.is_staff

    @property
    def has_course_access(self) -> bool:
        return self.is_participant or self.is_instructor

    @property
    def can_manage_enrollments(self) -> bool:
        """Instructors of the course and staff may create/edit runs and enroll,
        move or remove participants. Everyone else may only view."""
        return self.is_instructor or self.is_staff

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
    ctx = CourseContext(course=course, course_user=course_user, current_user=current_user)
    if course_user is not None and course_user.is_instructor:
        ctx.instructor_active_runs = (
            db.query(CourseRun)
            .filter(
                CourseRun.course_id == course.id,
                CourseRun.status == "active",
                CourseRun.instructor_id == current_user.id,
            )
            .order_by(CourseRun.start_date)
            .all()
        )
    return ctx


def require_instructor(
    ctx: CourseContext = Depends(get_course_context),
) -> CourseContext:
    if not (ctx.is_instructor or ctx.is_staff):
        raise HTTPException(status_code=403, detail="Instructor access required")
    return ctx


def require_course_run_view(
    ctx: CourseContext = Depends(get_course_context),
) -> CourseContext:
    """Access to a run's pages themselves — anyone with course access or staff.
    The mutating controls are gated separately by ``can_manage_enrollments``."""
    if not (ctx.has_course_access or ctx.is_staff):
        raise HTTPException(status_code=403, detail="Course access required")
    return ctx
