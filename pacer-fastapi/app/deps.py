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
    my_active_runs: list[CourseRun] = field(default_factory=list)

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
    my_active_runs = (
        db.query(CourseRun)
        .filter(
            CourseRun.course_id == course.id,
            CourseRun.instructor_id == current_user.id,
            CourseRun.status == "active",
        )
        .order_by(CourseRun.start_date, CourseRun.id)
        .all()
    )
    return CourseContext(course=course, course_user=course_user, my_active_runs=my_active_runs)


def require_instructor(
    ctx: CourseContext = Depends(get_course_context),
) -> CourseContext:
    if not ctx.is_instructor:
        raise HTTPException(status_code=403, detail="Instructor access required")
    return ctx


def require_run_manager(
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
) -> CourseContext:
    # Any instructor of the course, or any staff user, may manage its runs.
    if not (ctx.is_instructor or current_user.is_staff):
        raise HTTPException(status_code=403, detail="Instructor access required")
    return ctx


def require_run_viewer(
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
) -> CourseContext:
    # Run pages themselves are visible to anyone with course access; only the
    # mutating controls are restricted to instructors and staff.
    if not (ctx.has_course_access or current_user.is_staff):
        raise HTTPException(status_code=403, detail="Course access required")
    return ctx


ONLY_INSTRUCTORS_MESSAGE = "Only instructors can change enrollments."


class EnrollmentChangeNotAllowed(Exception):
    """A non-instructor attempted to change an enrollment."""

    def __init__(self, redirect_url: str) -> None:
        self.redirect_url = redirect_url


def require_enrollment_manager(
    slug: str,
    course_run_id: int,
    ctx: CourseContext = Depends(get_course_context),
    current_user: User = Depends(get_current_user),
) -> CourseContext:
    # Raised as a dependency so the refusal happens before CSRF/form validation.
    if not (ctx.is_instructor or current_user.is_staff):
        raise EnrollmentChangeNotAllowed(
            f"/courses/{slug}/instructor/courseruns/{course_run_id}/enrollments/"
        )
    return ctx
