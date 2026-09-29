"""Course runs: identity attributes and status

Revision ID: 003
Revises: 002
Create Date: 2026-04-01 00:00:00.000000

Adds semester, study program, course level, assigned instructor and a status
(active/completed/demo) to course_runs.

- Every pre-existing run gets a status of 'completed' if its scheduled
  offering period has already ended, otherwise 'active' — a pure function of
  the run's existing start and end dates.
- The four identity attributes are left unset (NULL): no value is fabricated
  or derived. They are entered later through the UI.
- The existing free-text title is untouched.
- No recorded result, registration, enrollment or participant is altered.
- Idempotent: running it again changes nothing observable.
"""
from __future__ import annotations

from datetime import datetime
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_fk(bind) -> bool:
    fks = sa.inspect(bind).get_foreign_keys("course_runs")
    return any(
        fk.get("referred_table") == "users"
        and "instructor_id" in (fk.get("constrained_columns") or [])
        for fk in fks
    )


def upgrade() -> None:
    bind = op.get_bind()
    columns = {c["name"] for c in sa.inspect(bind).get_columns("course_runs")}

    with op.batch_alter_table("course_runs") as batch:
        if "semester" not in columns:
            batch.add_column(sa.Column("semester", sa.String(10), nullable=True))
        if "study_program" not in columns:
            batch.add_column(sa.Column("study_program", sa.String(50), nullable=True))
        if "course_level" not in columns:
            batch.add_column(sa.Column("course_level", sa.String(50), nullable=True))
        if "instructor_id" not in columns:
            batch.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))
        if "status" not in columns:
            # Add nullable first so the table can be populated safely.
            batch.add_column(sa.Column("status", sa.String(20), nullable=True))
        if "instructor_id" in columns and not _has_fk(bind):
            batch.create_foreign_key(
                "fk_course_runs_instructor_users", "users", ["instructor_id"], ["id"]
            )

    # Status: 'completed' when the scheduled offering period has already
    # ended, otherwise 'active'. Pure function of the existing start/end
    # dates. Only rows without a status are touched, so re-runs change nothing.
    today = datetime.utcnow().date().isoformat()
    bind.execute(
        sa.text(
            "UPDATE course_runs "
            "SET status = CASE WHEN end_date < :today THEN 'completed' ELSE 'active' END "
            "WHERE status IS NULL"
        ),
        {"today": today},
    )


def downgrade() -> None:
    bind = op.get_bind()
    columns = {c["name"] for c in sa.inspect(bind).get_columns("course_runs")}

    with op.batch_alter_table("course_runs") as batch:
        if "instructor_id" in columns and _has_fk(bind):
            batch.drop_constraint("fk_course_runs_instructor_users", type_="foreignkey")
        for column in ("semester", "study_program", "course_level", "instructor_id", "status"):
            if column in columns:
                batch.drop_column(column)
