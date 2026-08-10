"""Add identity and status to course runs.

Revision ID: 003
Revises: 002
Create Date: 2026-08-11 00:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "003"
down_revision: str | None = "002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Identity cannot be inferred from dates or titles, so all identity columns
    # intentionally remain NULL for existing records.
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.add_column(sa.Column("semester", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("study_program", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("course_level", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("status", sa.String(20), nullable=False, server_default="active")
        )
        batch_op.create_foreign_key(
            "fk_course_runs_instructor_id_users", "users", ["instructor_id"], ["id"]
        )

    # This changes only the newly introduced status. Existing domain data is
    # otherwise untouched, including results outside today's accepted range.
    op.execute(
        sa.text(
            "UPDATE course_runs SET status = 'completed' "
            "WHERE end_date < CURRENT_DATE"
        )
    )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.drop_constraint("fk_course_runs_instructor_id_users", type_="foreignkey")
        batch_op.drop_column("status")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
