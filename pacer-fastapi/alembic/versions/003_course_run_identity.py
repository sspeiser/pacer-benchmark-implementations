"""Course run identity: semester, study program, course level, instructor, status

Revision ID: 003
Revises: 002
Create Date: 2026-08-18 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    from app.services.course_runs import apply_course_run_identity_migration

    conn = op.get_bind()
    inspector = sa.inspect(conn)
    if not inspector.has_table("course_runs"):
        return

    columns = {column["name"] for column in inspector.get_columns("course_runs")}

    # Identity attributes — all nullable, all left unset. The migration
    # fabricates no value; pre-existing runs surface as "Needs review".
    if "semester" not in columns:
        op.add_column("course_runs", sa.Column("semester", sa.String(20), nullable=True))
    if "study_program" not in columns:
        op.add_column("course_runs", sa.Column("study_program", sa.String(50), nullable=True))
    if "course_level" not in columns:
        op.add_column("course_runs", sa.Column("course_level", sa.String(50), nullable=True))
    if "instructor_id" not in columns:
        # Plain nullable integer: SQLite cannot add a column with an FK
        # constraint via ALTER TABLE. The ORM relationship carries the link.
        op.add_column("course_runs", sa.Column("instructor_id", sa.Integer(), nullable=True))

    # Status: backfilled as a pure function of the existing end date
    # (Completed if the offering period has already ended, else Active).
    if "status" not in columns:
        op.add_column("course_runs", sa.Column("status", sa.String(20), nullable=True))

    # Idempotent: only fills rows without a status, never overwrites one.
    apply_course_run_identity_migration(conn)


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    if not inspector.has_table("course_runs"):
        return

    columns = {column["name"] for column in inspector.get_columns("course_runs")}
    for name in ("status", "instructor_id", "course_level", "study_program", "semester"):
        if name in columns:
            op.drop_column("course_runs", name)
