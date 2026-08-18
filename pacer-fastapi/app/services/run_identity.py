"""Course run identity migration.

Pre-existing course runs gained four identity attributes (semester, study
program, course level, instructor) and a status. This module holds the
one-time, idempotent introduction of those columns.

Rules:
- status: ``completed`` if the run's offering period (``end_date``) has
  already ended, otherwise ``active`` — a pure function of the existing
  dates, tied to no particular dataset.
- the four identity attributes are left unset (NULL). No value is fabricated
  or derived; a person completes them through the edit form later.
- no recorded result, registration, enrollment or participant is touched.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection


def apply_course_run_identity(conn: Connection) -> None:
    """Add the identity columns to ``course_runs`` and backfill status.

    Idempotent: each column is only added if missing, and the status backfill
    only runs the moment the status column is created — a second run changes
    nothing observable.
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
        conn.execute(text("ALTER TABLE course_runs ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'active'"))
        today = date.today().isoformat()
        conn.execute(
            text("UPDATE course_runs SET status = 'completed' WHERE end_date < :today"),
            {"today": today},
        )
