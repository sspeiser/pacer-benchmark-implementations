"""Course run identity: semester, study program, course level, instructor, status

Revision ID: 003
Revises: 002
Create Date: 2026-08-18 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    from app.services.run_identity import apply_course_run_identity

    # Idempotent: adds the identity columns only if missing, backfills status
    # only the moment the status column is created, and never touches any
    # recorded result, registration, enrollment or participant.
    apply_course_run_identity(op.get_bind())


def downgrade() -> None:
    from alembic import op  # noqa: F811
    from sqlalchemy import inspect, text

    conn = op.get_bind()
    inspector = inspect(conn)
    if not inspector.has_table("course_runs"):
        return

    columns = {column["name"] for column in inspector.get_columns("course_runs")}
    for column in ("status", "instructor_id", "course_level", "study_program", "semester"):
        if column in columns:
            conn.execute(text(f"ALTER TABLE course_runs DROP COLUMN {column}"))
