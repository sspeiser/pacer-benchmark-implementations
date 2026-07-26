"""Course runs become identity-bearing entities

Adds semester, study_program, course_level, instructor and status to course
runs. Pre-existing runs keep their title and dates untouched; their status is
derived purely from their dates (Completed if the offering period has already
ended, otherwise Active) and their four identity attributes are left unset
(Needs review), to be filled in later through the UI.

Revision ID: 003
Revises: 002
Create Date: 2026-07-26 00:00:00.000000

"""
from __future__ import annotations

from datetime import date
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_columns(table: str) -> set[str]:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    return {col["name"] for col in insp.get_columns(table)}


def upgrade() -> None:
    existing = _existing_columns("course_runs")

    with op.batch_alter_table("course_runs") as batch:
        if "semester" not in existing:
            batch.add_column(sa.Column("semester", sa.String(20), nullable=True))
        if "study_program" not in existing:
            batch.add_column(sa.Column("study_program", sa.String(50), nullable=True))
        if "course_level" not in existing:
            batch.add_column(sa.Column("course_level", sa.String(50), nullable=True))
        if "instructor_id" not in existing:
            # Plain column here — a named FK constraint would be required under
            # SQLite batch mode, and the ORM relationship carries the FK anyway.
            batch.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))
        if "status" not in existing:
            batch.add_column(
                sa.Column("status", sa.String(20), nullable=False, server_default="active")
            )

    # Derive the status of every pre-existing run purely from its dates: a run
    # whose scheduled offering period has already ended is Completed, otherwise
    # Active. This does not touch the four identity attributes, which stay unset.
    conn = op.get_bind()
    today = date.today().isoformat()
    conn.execute(
        sa.text("UPDATE course_runs SET status = 'completed' WHERE end_date < :today"),
        {"today": today},
    )
    conn.execute(
        sa.text("UPDATE course_runs SET status = 'active' WHERE end_date >= :today"),
        {"today": today},
    )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch:
        batch.drop_column("status")
        batch.drop_column("instructor_id")
        batch.drop_column("course_level")
        batch.drop_column("study_program")
        batch.drop_column("semester")
