"""Course run identity migration.

Pre-existing course runs predate the identity attributes (semester, study
program, course level, instructor) and the status. The status can be derived
as a pure function of a run's existing dates — *Completed* if the scheduled
offering period has already ended, otherwise *Active* — so it is backfilled
automatically. The identity attributes are deliberately left unset: no value
is fabricated, and each pre-existing run surfaces as "Needs review" until a
person completes them through the edit form.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection


def apply_course_run_identity_migration(conn: Connection) -> None:
    """Backfill ``course_runs.status`` for old-shape rows.

    Idempotent: only rows without a status are touched, so a second run
    changes nothing observable. Runs with a future end date become
    ``active``; runs whose end date has already passed become ``completed``.
    """
    inspector = inspect(conn)
    if not inspector.has_table("course_runs"):
        return

    columns = {column["name"] for column in inspector.get_columns("course_runs")}
    if "status" not in columns or "end_date" not in columns:
        return

    today = date.today().isoformat()
    conn.execute(
        text(
            """
            UPDATE course_runs
            SET status = CASE WHEN end_date < :today THEN 'completed' ELSE 'active' END
            WHERE status IS NULL OR status = ''
            """
        ),
        {"today": today},
    )
