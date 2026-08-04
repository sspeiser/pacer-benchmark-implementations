from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from app.models import CourseRun, User

# Semester format: YYYY-SS or YYYY-WS (e.g., 2026-WS, 2026-SS)
SEMESTER_PATTERN = re.compile(r"^\d{4}-(SS|WS)$")

STUDY_PROGRAMS = ["BIF", "BWI"]
COURSE_LEVELS = ["PRO-1", "PRO-2"]


class CourseRunService:
    """Service for managing course runs."""

    def __init__(self, db: Session, course_id: int) -> None:
        self.db = db
        self.course_id = course_id

    def get_candidates_for_instructor(self) -> list[User]:
        """Get all users who can be assigned as instructor for a run.

        Returns every staff user of the application together with every
        instructor of the course (Requirement 6).
        """
        from app.models import CourseUser
        from app.models import User as UserModel

        # Get all instructors of this course
        course_instructor_ids = [
            cu.user_id
            for cu in self.db.query(CourseUser)
            .filter(
                CourseUser.course_id == self.course_id,
                CourseUser.is_instructor == True,  # noqa: E712
            )
            .all()
        ]

        # Get all staff users who are NOT already instructors of this course
        other_staff = (
            self.db.query(UserModel)
            .filter(
                UserModel.is_staff == True,  # noqa: E712
                ~UserModel.id.in_(course_instructor_ids),
            )
            .all()
        )

        # Get course instructors
        course_instructors = self.db.query(UserModel).filter(UserModel.id.in_(course_instructor_ids)).all()

        # Combine and deduplicate by id, preserving order (instructors first)
        seen_ids: set[int] = set()
        result: list[User] = []

        for user in course_instructors + other_staff:
            if user.id not in seen_ids:
                seen_ids.add(user.id)
                result.append(user)

        return result

    def validate_semester(self, semester: str | None, status: str) -> tuple[bool, str]:
        """Validate semester format.

        Returns (is_valid, error_message).
        Demo runs can have any semester format or none at all (Requirement 7).
        """
        if status.lower() == "demo":
            return True, ""

        if not semester:
            return False, "Semester must look like 2026-WS or 2026-SS."

        if not SEMESTER_PATTERN.match(semester):
            return False, "Semester must look like 2026-WS or 2026-SS."

        return True, ""

    def create(self, data: dict[str, Any]) -> CourseRun:
        """Create a new course run."""
        run = CourseRun(
            course_id=self.course_id,
            title=data["title"],
            semester=data.get("semester"),
            study_program=data.get("study_program"),
            course_level=data.get("course_level"),
            instructor_id=data.get("instructor_id") or None,
            status=data.get("status", "Active"),
            start_date=data["start_date"],
            end_date=data["end_date"],
            weeks=data.get("weeks", 12),
            excluded_weeks="[]",
            test_date_count=data.get("test_date_count", 6),
            enrollment_open=True,
        )
        self.db.add(run)
        self.db.commit()
        return run

    def update(self, course_run_id: int, data: dict[str, Any]) -> CourseRun:
        """Update an existing course run."""
        run = self.db.get(CourseRun, course_run_id)
        if not run or run.course_id != self.course_id:
            raise ValueError("Course run not found")

        run.title = data["title"]
        run.semester = data.get("semester")
        run.study_program = data.get("study_program")
        run.course_level = data.get("course_level")
        run.instructor_id = data.get("instructor_id") or None
        run.status = data.get("status", "Active")
        run.start_date = data["start_date"]
        run.end_date = data["end_date"]
        run.weeks = data.get("weeks", 12)

        self.db.commit()
        return run


def get_course_runs(
    db: Session,
    course_id: int,
    status_filter: str | None = None,
    instructor_scope: str | None = None,
    current_user_id: int | None = None,
) -> list[CourseRun]:
    """Get course runs with optional filtering.

    Args:
        db: Database session
        course_id: Course ID to filter by
        status_filter: Filter by status ("Active", "Completed", "Demo", or None for all)
        instructor_scope: "My runs" or "All runs". If "My runs", filters to runs where current_user is instructor.
        current_user_id: Current user's ID (required if instructor_scope is "My runs")

    Returns sorted by semester descending, study program ascending, course level ascending.
    """
    query = db.query(CourseRun).filter(CourseRun.course_id == course_id)

    # Status filter
    if status_filter and status_filter != "All":
        query = query.filter(CourseRun.status == status_filter)

    # Scope: My runs vs All runs
    if instructor_scope == "My runs" and current_user_id is not None:
        query = query.filter(CourseRun.instructor_id == current_user_id)

    results = query.all()

    # Sort in Python since SQLite doesn't easily support our complex sort
    def get_semester_sort_key(run: CourseRun) -> tuple[int, int]:
        """Return (year_desc, term_order) for sorting. Nulls return high value to sort last."""
        if run.semester and SEMESTER_PATTERN.match(run.semester):
            year = -int(run.semester[:4])  # Negative for descending order
            term_order = 0 if run.semester[5:] == "SS" else 1  # SS before WS within same year
            return (year, term_order)
        return (9999, 1)  # Nulls sort last

    def run_sort_key(run: CourseRun) -> tuple[int, int, str | None, str | None]:
        sem_key = get_semester_sort_key(run)
        return (sem_key[0], sem_key[1], run.study_program, run.course_level)

    results.sort(key=run_sort_key)
    return results
