"""Course-run identity attributes.

Holds the allowed value sets and the one-time, idempotent migration that
gives pre-existing course runs a status while leaving the four identity
attributes (semester, study program, course level, instructor) unset.
"""

from __future__ import annotations

import re
from datetime import date

from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection

# Status values stored on a course run (lowercase); displayed as Active /
# Completed / Demo.
COURSE_RUN_STATUSES: tuple[str, ...] = ("active", "completed", "demo")

# Allowed identity values. Extensible by a future change; no UI manages them.
STUDY_PROGRAMS: tuple[str, ...] = ("BIF", "BWI")
COURSE_LEVELS: tuple[str, ...] = ("PRO-1", "PRO-2")

# A semester is a four-digit year, a hyphen, then SS (summer) or WS (winter).
SEMESTER_RE = re.compile(r"^\d{4}-(SS|WS)$")

NEEDS_REVIEW = "Needs review"


def semester_is_valid(semester: str) -> bool:
    return SEMESTER_RE.match(semester) is not None


def apply_course_run_identity_migration(conn: Connection) -> None:
    """Bring the ``course_runs`` table up to the identity-bearing shape.

    Idempotent and safe against old-shape data: each column is added only if
    missing, and the status backfill only touches rows that have no status.
    Pre-existing runs get ``completed`` if their offering period has already
    ended (a pure function of their start/end dates), otherwise ``active``;
    the four identity attributes are left unset and are completed later
    through the edit form. No other data is touched.
    """
    inspector = inspect(conn)
    if not inspector.has_table("course_runs"):
        return

    columns = {column["name"] for column in inspector.get_columns("course_runs")}
    if "semester" not in columns:
        conn.execute(text("ALTER TABLE course_runs ADD COLUMN semester VARCHAR(20)"))
    if "study_program" not in columns:
        conn.execute(text("ALTER TABLE course_runs ADD COLUMN study_program VARCHAR(50)"))
    if "course_level" not in columns:
        conn.execute(text("ALTER TABLE course_runs ADD COLUMN course_level VARCHAR(50)"))
    if "instructor_id" not in columns:
        conn.execute(text("ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users (id)"))
    if "status" not in columns:
        conn.execute(text("ALTER TABLE course_runs ADD COLUMN status VARCHAR(20)"))
        # Backfill pre-existing runs only; a second run is a no-op.
        conn.execute(
            text(
                "UPDATE course_runs "
                "SET status = CASE WHEN end_date < :today THEN 'completed' ELSE 'active' END "
                "WHERE status IS NULL"
            ),
            {"today": date.today().isoformat()},
        )
