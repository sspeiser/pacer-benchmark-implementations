"""Add identity attributes and status to course runs

Each course run gains four identity attributes (semester, study program,
course level, assigned instructor) plus a status (active / completed / demo).

The four identity attributes are added empty: this migration fabricates no
value and derives none from data that does not determine it, so every
pre-existing run starts flagged for review until a person completes the
attributes through the edit form.

The status is derived purely from the run's existing dates: a run whose
offering period (end_date) has already ended becomes 'completed', otherwise
'active'. The free-text title is left untouched, and no recorded result,
registration, enrollment or participant row is altered.

Revision ID: 003
Revises: 002
Create Date: 2026-08-18 00:00:00.000000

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
    op.add_column("course_runs", sa.Column("semester", sa.String(20), nullable=True))
    op.add_column("course_runs", sa.Column("study_program", sa.String(50), nullable=True))
    op.add_column("course_runs", sa.Column("course_level", sa.String(50), nullable=True))
    # (No FK constraint here: SQLite's ALTER TABLE ADD COLUMN does not support
    # REFERENCES clauses. Enabling pragma-based FK enforcement is not in use.)
    op.add_column("course_runs", sa.Column("instructor_id", sa.Integer(), nullable=True))
    op.add_column("course_runs", sa.Column("status", sa.String(20), nullable=False, server_default="active"))
    # Derive the initial status purely from the run's existing end date.
    today = date.today().isoformat()
    op.execute(
        f"UPDATE course_runs SET status = CASE WHEN end_date < '{today}' THEN 'completed' ELSE 'active' END"
    )


def downgrade() -> None:
    op.drop_column("course_runs", "status")
    op.drop_column("course_runs", "instructor_id")
    op.drop_column("course_runs", "course_level")
    op.drop_column("course_runs", "study_program")
    op.drop_column("course_runs", "semester")
