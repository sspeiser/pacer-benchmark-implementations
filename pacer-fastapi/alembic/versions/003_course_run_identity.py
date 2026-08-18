"""Add identity attributes and status to course runs

Revision ID: 003
Revises: 002
Create Date: 2026-08-18 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
from sqlalchemy import text

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    from app.services.course_run import apply_course_run_identity_migration

    # Idempotent: adds each missing column and backfills the status of
    # pre-existing runs (completed if its offering period has ended,
    # otherwise active) without fabricating any identity value and without
    # touching results, registrations, enrollments or participants.
    apply_course_run_identity_migration(op.get_bind())


def downgrade() -> None:
    conn = op.get_bind()
    for column in ("semester", "study_program", "course_level", "instructor_id", "status"):
        conn.execute(text(f"ALTER TABLE course_runs DROP COLUMN {column}"))
