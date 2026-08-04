from __future__ import annotations

import json
import re
from datetime import date as dt_date
from typing import TYPE_CHECKING

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models import Course, CourseRun, User

if TYPE_CHECKING:
    pass


class SemesterFormatError(Exception):
    """Raised when semester format is invalid."""

    def __init__(self) -> None:
        super().__init__("Semester must look like 2026-WS or 2026-SS.")


SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")


def validate_semester(semester: str | None, status: str) -> None:
    """Validate semester format.

    Demo runs are exempt from the format rule.
    Raises SemesterFormatError if invalid.
    """
    if status == "demo":
        return  # Demo runs can have any semester or none

    if semester is not None and not SEMESTER_PATTERN.match(semester):
        raise SemesterFormatError()


def get_available_instructors(db: Session, course: Course) -> list[tuple[int, str]]:
    """Get all users who can be assigned as instructor.

    Returns staff users + course instructors.
    Each tuple is (user_id, username).
    """
    # Get course instructors
    from app.models import CourseUser

    course_instructor_ids = [
        cu.user_id
        for cu in db.query(CourseUser.user_id)
        .filter(
            CourseUser.course_id == course.id,
            CourseUser.is_instructor == True,  # noqa: E712
        )
        .all()
    ]

    # Get all staff users + course instructors
    query = (
        db.query(User.id, User.username)
        .filter(
            (User.is_staff == True)  # noqa: E712
            | (User.id.in_(course_instructor_ids))
        )
        .order_by(User.username)
    )

    return [(u.id, u.username) for u in query.all()]


def create_course_run(
    db: Session,
    course_id: int,
    title: str,
    semester: str | None,
    study_program: str | None,
    course_level: str | None,
    instructor_id: int | None,
    status: str,
    start_date: dt_date,
    end_date: dt_date,
    weeks: int = 12,
    excluded_weeks: list[int] | None = None,
    test_date_count: int = 6,
) -> CourseRun:
    """Create a new course run.

    Raises SemesterFormatError if semester is invalid for non-Demo runs.
    """
    validate_semester(semester, status)

    excluded_weeks_json = "[]"
    if excluded_weeks:
        excluded_weeks_json = json.dumps(excluded_weeks)

    course_run = CourseRun(
        course_id=course_id,
        title=title,
        semester=semester,
        study_program=study_program,
        course_level=course_level,
        instructor_id=instructor_id,
        status=status,
        start_date=start_date,
        end_date=end_date,
        weeks=weeks,
        excluded_weeks=excluded_weeks_json,
        test_date_count=test_date_count,
    )

    db.add(course_run)
    db.commit()

    return course_run


def update_course_run(
    db: Session,
    course_run_id: int,
    title: str | None = None,
    semester: str | None = None,
    study_program: str | None = None,
    course_level: str | None = None,
    instructor_id: int | None = None,
    status: str | None = None,
    start_date: dt_date | None = None,
    end_date: dt_date | None = None,
    weeks: int | None = None,
    excluded_weeks: list[int] | None = None,
    test_date_count: int | None = None,
) -> CourseRun:
    """Update an existing course run.

    Raises SemesterFormatError if semester is invalid for non-Demo runs.
    Returns the updated course run (or raises HTTPException if not found).
    """
    course_run = db.get(CourseRun, course_run_id)
    if not course_run:
        raise HTTPException(status_code=404, detail="Course run not found")

    # Validate semester before making changes
    new_status = status if status is not None else course_run.status
    validate_semester(semester, new_status)

    if title is not None:
        course_run.title = title
    if semester is not None:
        course_run.semester = semester
    if study_program is not None:
        course_run.study_program = study_program
    if course_level is not None:
        course_run.course_level = course_level
    if instructor_id is not None:
        course_run.instructor_id = instructor_id
    if status is not None:
        course_run.status = status
    if start_date is not None:
        course_run.start_date = start_date
    if end_date is not None:
        course_run.end_date = end_date
    if weeks is not None:
        course_run.weeks = weeks
    if test_date_count is not None:
        course_run.test_date_count = test_date_count

    if excluded_weeks is not None:
        course_run.excluded_weeks = json.dumps(excluded_weeks)

    db.commit()

    return course_run
