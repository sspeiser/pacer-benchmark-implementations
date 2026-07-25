from __future__ import annotations

import re

from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from app.models import Course, CourseRun, CourseUser, User

SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")

STUDY_PROGRAMS = ["BIF", "BWI"]
COURSE_LEVELS = ["PRO-1", "PRO-2"]
STATUSES = ["active", "completed", "demo"]
STATUS_LABELS = {"active": "Active", "completed": "Completed", "demo": "Demo"}
STATUS_CSS_CLASSES = {"active": "status-blue", "completed": "status-completed", "demo": "status-grey"}

SEMESTER_FORMAT_ERROR = "Semester must look like 2026-WS or 2026-SS."


def needs_review(run: CourseRun) -> bool:
    return not (run.study_program and run.course_level and run.instructor_id)


def validate_semester(semester: str, status: str) -> str | None:
    """Return an error message if the semester is invalid, otherwise None.

    A blank semester is left as "not set yet" rather than rejected — otherwise a
    pre-existing (migrated) run could never have its other attributes edited
    without also being forced to supply a semester in the same step.
    """
    if status == "demo" or not semester:
        return None
    if not SEMESTER_RE.match(semester):
        return SEMESTER_FORMAT_ERROR
    return None


def instructor_candidates(db: Session, course: Course) -> list[User]:
    """Every staff user, together with every instructor of the course."""
    staff_ids = db.query(User.id).filter(User.is_staff == True)  # noqa: E712
    course_instructor_ids = db.query(CourseUser.user_id).filter(
        CourseUser.course_id == course.id, CourseUser.is_instructor == True  # noqa: E712
    )
    return (
        db.query(User)
        .filter(or_(User.id.in_(staff_ids), User.id.in_(course_instructor_ids)))
        .order_by(User.username)
        .all()
    )


def instructor_options(db: Session, course: Course, current_instructor: User | None) -> list[User]:
    """Instructor candidates, guaranteed to include the run's current instructor."""
    candidates = instructor_candidates(db, course)
    if current_instructor and current_instructor.id not in {u.id for u in candidates}:
        candidates.append(current_instructor)
        candidates.sort(key=lambda u: u.username)
    return candidates


def list_course_runs(
    db: Session,
    course: Course,
    status_filter: str,
    scope: str,
    current_user_id: int,
) -> list[CourseRun]:
    query = (
        db.query(CourseRun)
        .options(
            selectinload(CourseRun.enrollments),
            selectinload(CourseRun.test_dates),
            selectinload(CourseRun.instructor),
        )
        .filter(CourseRun.course_id == course.id)
    )
    if status_filter in STATUSES:
        query = query.filter(CourseRun.status == status_filter)
    if scope == "mine":
        query = query.filter(CourseRun.instructor_id == current_user_id)

    return query.order_by(CourseRun.semester.desc(), CourseRun.study_program.asc(), CourseRun.course_level.asc()).all()
