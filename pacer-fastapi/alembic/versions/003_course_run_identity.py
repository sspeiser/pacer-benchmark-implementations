"""Course runs gain identity attributes (semester, study program, course level,
instructor) and a status

Revision ID: 003
Revises: 002
Create Date: 2026-08-10 00:00:00.000000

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


def upgrade() -> None:
    conn = op.get_bind()
    existing = {row[1] for row in conn.execute(sa.text("PRAGMA table_info(course_runs)"))}

    if "semester" not in existing:
        op.add_column("course_runs", sa.Column("semester", sa.String(length=20), nullable=True))
    if "study_program" not in existing:
        op.add_column("course_runs", sa.Column("study_program", sa.String(length=20), nullable=True))
    if "course_level" not in existing:
        op.add_column("course_runs", sa.Column("course_level", sa.String(length=20), nullable=True))
    if "instructor_id" not in existing:
        # Plain integer column: SQLite cannot ALTER in a foreign-key constraint,
        # and the users reference is enforced at the ORM level.
        op.add_column("course_runs", sa.Column("instructor_id", sa.Integer(), nullable=True))
    if "status" not in existing:
        op.add_column(
            "course_runs",
            sa.Column("status", sa.String(length=20), nullable=False, server_default="active"),
        )
        # A run whose offering period has already ended is completed; every
        # other pre-existing run stays active. The identity attributes are
        # deliberately left unset (Needs review) — no value is fabricated.
        conn.execute(
            sa.text("UPDATE course_runs SET status = 'completed' WHERE end_date < :today"),
            {"today": date.today().isoformat()},
        )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.drop_column("status")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
