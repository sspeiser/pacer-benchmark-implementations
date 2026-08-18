"""Give course runs identity attributes and a status

Adds ``semester``, ``study_program``, ``course_level``, ``instructor_id`` and
``status`` to ``course_runs``.

The ``status`` of every pre-existing run is set by a rule that is a pure
function of its existing dates: *Completed* if its scheduled offering period
has already ended (``end_date`` before today), otherwise *Active*.

The four identity attributes are deliberately left UNSET (NULL). Nothing is
fabricated or derived; runs surface as **Needs review** until a person enters
the real values through the edit form.

No recorded result, registration, enrollment or participant is altered.

Idempotent: if the database already has the new shape, the migration is a
no-op.

Revision ID: 003
Revises: 002
Create Date: 2026-08-18 00:00:00.000000

"""
from __future__ import annotations

from datetime import date

from alembic import op
from sqlalchemy import text

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: str = "002"
branch_labels: list[str] = []
depends_on: list[str] = []

NEW_COLUMNS = {
    "semester",
    "study_program",
    "course_level",
    "instructor_id",
    "status",
}


def _columns_in_table(conn, table: str) -> set[str]:
    return {row[1] for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()}


def upgrade() -> None:
    conn = op.get_bind()
    columns = _columns_in_table(conn, "course_runs")

    if NEW_COLUMNS <= columns:
        # Already in the new shape -- re-running changes nothing observable.
        # (In particular we must not re-derive status and clobber values a
        # person entered through the UI.)
        return

    conn.execute(text("ALTER TABLE course_runs ADD COLUMN semester TEXT"))
    conn.execute(text("ALTER TABLE course_runs ADD COLUMN study_program TEXT"))
    conn.execute(text("ALTER TABLE course_runs ADD COLUMN course_level TEXT"))
    conn.execute(text("ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users (id)"))
    conn.execute(text("ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active'"))

    # Assign every pre-existing run a status from its offering period:
    # Completed if it has already ended, otherwise Active. A pure function of
    # the run's existing start/end dates, tied to no particular dataset.
    # (Safe here: the column was just created in this branch; re-runs return
    # early above and never touch existing status values.)
    today = date.today().isoformat()
    conn.execute(
        text(
            """
            UPDATE course_runs
            SET status = CASE
                    WHEN date(end_date) < date(:today) THEN 'completed'
                    ELSE 'active'
                END
            """
        ),
        {"today": today},
    )

    count = conn.execute(text("SELECT COUNT(*) FROM course_runs")).scalar()
    print(f"Course run identity attributes applied to {count} course run(s).")


def downgrade() -> None:
    conn = op.get_bind()
    if not (NEW_COLUMNS <= _columns_in_table(conn, "course_runs")):
        return
    conn.execute(text("ALTER TABLE course_runs DROP COLUMN status"))
    conn.execute(text("ALTER TABLE course_runs DROP COLUMN instructor_id"))
    conn.execute(text("ALTER TABLE course_runs DROP COLUMN course_level"))
    conn.execute(text("ALTER TABLE course_runs DROP COLUMN study_program"))
    conn.execute(text("ALTER TABLE course_runs DROP COLUMN semester"))
