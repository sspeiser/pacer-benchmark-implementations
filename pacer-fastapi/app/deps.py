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
    is_staff_or_admin: bool = False  # Override if user is staff and not enrolled as anything else

    @property
    def _is_enrolled_as_instructor(self) -> bool:
        return self.course_user is not None and self.course_user.is_instructor

    @property
    def is_participant(self) -> bool:
        # Staff users implicitly have instructor privileges (for admin access)
        if self.is_staff_or_admin or (
            self.course_user is not None 
            and self.course_user.is_participant 
            and not self._is_enrolled_as_instructor
        ):
            return True
        return False

    @property
    def is_instructor(self) -> bool:
        # Staff users are considered instructors/admins for all course operations,
        # or if they're explicitly enrolled as instructor in the course.
        return self.is_staff_or_admin or self._is_enrolled_as_instructor

    @property
    def has_course_access(self) -> bool:
        # Grant access to staff users regardless of enrollment status, and to 
       # participants/instructors who are enrolled. Non-enrolled non-staff get no access.
        if self.is_staff_or_admin or (self.course_user is not None):
            return True
        return False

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
    return CourseContext(course=course, course_user=course_user, is_staff_or_admin=current_user.is_staff)


def require_instructor(
    ctx: CourseContext = Depends(get_course_context),
) -> CourseContext:
    if not ctx.is_instructor:
        raise HTTPException(status_code=403, detail="Instructor access required")
    return ctx
