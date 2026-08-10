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
    # All identity columns intentionally remain nullable. Existing dates do not
    # determine a run's real semester, program, level, or supervisor.
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.add_column(sa.Column("semester", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("study_program", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("course_level", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("status", sa.String(20), nullable=True))
        batch_op.create_foreign_key("fk_course_runs_instructor_id_users", "users", ["instructor_id"], ["id"])

    # This is the only backfill: whether the already scheduled offering has
    # ended is determined by its end date. No identity value is fabricated.
    op.execute(
        sa.text(
            "UPDATE course_runs SET status = CASE "
            "WHEN end_date < CURRENT_DATE THEN 'completed' ELSE 'active' END "
            "WHERE status IS NULL"
        )
    )

    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.alter_column(
            "status",
            existing_type=sa.String(20),
            nullable=False,
            server_default="active",
        )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.drop_constraint("fk_course_runs_instructor_id_users", type_="foreignkey")
        batch_op.drop_column("status")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
