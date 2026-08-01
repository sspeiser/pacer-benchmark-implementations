from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.auth import get_session_user_id
from app.database import get_db
from app.models import Course, User


def get_course_run_instructor_ids(
    slug: str | None = None,
    is_staff: bool | None = True,  # When False (e.g., Demo runs), returns all users who have any role in course
) -> list[int]:
    """Return user IDs that can be instructors.

    Always includes staff users of the application + every instructor of the specified course.

    Args:
        slug: The course's slug; if None, return just the global staff users (no course-specific).

    Returns:
        List of user ids sorted ascending by username for consistent ordering in select controls.
    """
    db = next(get_db())  # type: ignore[assignment-missing]
    try:
        result: list[int] = []

        if slug is None:
            # Only staff users from the application (for Demo runs or when no course context)
            query_result = (
                db.query(User).filter(User.is_staff == True, User.is_active == True).all()  # type: ignore[arg-type]
            )
            result.extend(u.id for u in query_result if hasattr(u, "id"))
        else:
            course = next(db.query(Course).filter(Course.slug == slug), None)

            # First add all staff users of the application (instructors can be assigned even without being a course instructor yet)
            result.extend(
                u.id for u in db.query(User).filter(User.is_staff == True, User.is_active == True).all() if hasattr(u, "id")  # type: ignore[arg-type]
            )

            # Then add every user who is an instructor of this course (is_instructor=True) regardless of staff role
            if course and slug:
                result.extend(
                    cu.user_id for cu in db.query(CourseUser).filter(CourseUser.course_id == course.id, CourseUser.is_instructor == True).all()  # type: ignore[arg-type]
                )

        return sorted(set(result))
    finally:
        db.close()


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
) -> CourseContext:
    if not ctx.is_instructor:
        raise HTTPException(status_code=403, detail="Instructor access required")
    return ctx
