"""Course-run identity: validation, parsing and helper queries.

Business rules live here; routers stay thin. See the spec "Course runs become
identity-bearing, addressable entities" for the contract this implements.
"""
from __future__ import annotations

import re
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Course, CourseUser, User

# Semester format: four-digit year, hyphen, then SS (summer) or WS (winter).
# Lowercase and any other form are rejected — except for Demo runs, for which
# the format is not enforced at all.
SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")
SEMESTER_ERROR = "Semester must look like 2026-WS or 2026-SS."

# Value sets for the identity selects. Extensible by a future change; this
# change adds no interface for managing the value set.
STUDY_PROGRAMS: list[str] = ["BIF", "BWI"]
COURSE_LEVELS: list[str] = ["PRO-1", "PRO-2"]

# Status values (lowercase form) and their display labels.
RUN_STATUSES: list[str] = ["active", "completed", "demo"]
RUN_STATUS_LABELS: dict[str, str] = {"active": "Active", "completed": "Completed", "demo": "Demo"}


def status_label(status: str | None) -> str:
    """Display label for a run status value (falls back to Active)."""
    return RUN_STATUS_LABELS.get((status or "").lower(), "Active")


def instructor_candidates(db: Session, course: Course) -> list[User]:
    """Every staff user of the application together with every instructor of
    the course, deduplicated, sorted by username.

    Lets a staff user who is not yet a course instructor be assigned as one,
    and keeps the select non-empty for courses without instructor accounts.
    """
    staff = (
        db.execute(
            select(User).where(User.is_staff.is_(True), User.is_active.is_(True)).order_by(User.username)
        )
        .scalars()
        .all()
    )
    course_instructors = (
        db.execute(
            select(User)
            .join(CourseUser, CourseUser.user_id == User.id)
            .where(CourseUser.course_id == course.id, CourseUser.is_instructor.is_(True))
            .order_by(User.username)
        )
        .scalars()
        .all()
    )

    result: list[User] = []
    seen: set[int] = set()
    for user in (*staff, *course_instructors):
        if user.id not in seen:
            seen.add(user.id)
            result.append(user)
    return result


def parse_excluded_weeks(raw: str) -> list[int]:
    """Parse a free-form comma/space-separated list of week numbers."""
    weeks: list[int] = []
    for part in re.split(r"[\s,;]+", (raw or "").strip()):
        if part.isdigit():
            number = int(part)
            if number > 0 and number not in weeks:
                weeks.append(number)
    return weeks


def parse_run_fields(data: dict[str, str]) -> tuple[dict, list[str]]:
    """Validate and normalize the create/edit form payload.

    Returns (fields, errors). Fields are ready to write onto a CourseRun
    (excluded weeks as a list of ints). An empty error list means the run
    may be created/updated.
    """
    errors: list[str] = []

    title = (data.get("title") or "").strip()
    if not title:
        errors.append("Title is required.")

    status = (data.get("status") or "").strip().lower()
    if status not in RUN_STATUSES:
        status = "active"

    semester_raw = (data.get("semester") or "").strip()
    # The format rule applies to the semester when one is given. Runs without
    # a semester stay as they are; their indicator is the "Needs review"
    # treatment of the other identity attributes.
    if semester_raw and status != "demo" and not SEMESTER_RE.fullmatch(semester_raw):
        errors.append(SEMESTER_ERROR)

    study_program = (data.get("study_program") or "").strip()
    if study_program not in STUDY_PROGRAMS:
        study_program = ""

    course_level = (data.get("course_level") or "").strip()
    if course_level not in COURSE_LEVELS:
        course_level = ""

    instructor_id: int | None = None
    instructor_raw = (data.get("instructor") or "").strip()
    if instructor_raw.isdigit():
        instructor_id = int(instructor_raw)

    def parse_date(field: str, label: str) -> date | None:
        value = (data.get(field) or "").strip()
        try:
            return date.fromisoformat(value)
        except ValueError:
            errors.append(f"{label} is required and must be a valid date.")
            return None

    start_date = parse_date("start_date", "Start date")
    end_date = parse_date("end_date", "End date")

    weeks = 12
    try:
        weeks = max(1, int((data.get("weeks") or "").strip() or 12))
    except ValueError:
        weeks = 12

    test_date_count = 6
    try:
        test_date_count = max(0, int((data.get("test_date_count") or "").strip() or 6))
    except ValueError:
        test_date_count = 6

    fields: dict = {
        "title": title,
        "semester": semester_raw or None,
        "study_program": study_program or None,
        "course_level": course_level or None,
        "instructor_id": instructor_id,
        "status": status,
        "start_date": start_date,
        "end_date": end_date,
        "weeks": weeks,
        "excluded_weeks": parse_excluded_weeks(data.get("excluded_weeks") or ""),
        "test_date_count": test_date_count,
    }
    return fields, errors
