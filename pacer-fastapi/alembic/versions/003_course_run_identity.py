"""Add identity fields to course runs.

Revision ID: 003
Revises: 002
"""
from __future__ import annotations

from datetime import date
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.add_column(sa.Column("semester", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("study_program", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("course_level", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("status", sa.String(length=20), nullable=True))
        batch_op.create_foreign_key("fk_course_runs_instructor", "users", ["instructor_id"], ["id"])

    # Existing offerings retain their unknown identity.  Status is the only
    # fact that can be derived from the old record.
    today = date.today().isoformat()
    bind = op.get_bind()
    bind.execute(sa.text("UPDATE course_runs SET status = CASE WHEN end_date < :today THEN 'completed' ELSE 'active' END WHERE status IS NULL"), {"today": today})
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.alter_column("status", existing_type=sa.String(length=20), nullable=False)


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.drop_constraint("fk_course_runs_instructor", type_="foreignkey")
        batch_op.drop_column("status")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
