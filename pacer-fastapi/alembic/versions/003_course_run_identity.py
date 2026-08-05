"""Add identity fields to course runs.

Revision ID: 003
Revises: 002
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Nullable identity fields intentionally leave historical offerings for a
    # person to review.  The status is the only fact derivable from old data.
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.add_column(sa.Column("semester", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("study_program", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("course_level", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("status", sa.String(20), nullable=True))
        batch_op.create_foreign_key("fk_course_runs_instructor_id_users", "users", ["instructor_id"], ["id"])

    bind = op.get_bind()
    bind.execute(sa.text("""
        UPDATE course_runs
        SET status = CASE WHEN end_date < CURRENT_DATE THEN 'completed' ELSE 'active' END
        WHERE status IS NULL
    """))


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.drop_constraint("fk_course_runs_instructor_id_users", type_="foreignkey")
        batch_op.drop_column("status")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
