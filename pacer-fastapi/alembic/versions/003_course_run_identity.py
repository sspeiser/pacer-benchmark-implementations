"""Give course runs their identity attributes.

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
    # person to review.  The server default makes adding status safe on SQLite.
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.add_column(sa.Column("semester", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("study_program", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("course_level", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("status", sa.String(length=20), nullable=False, server_default="active"))
        batch_op.create_foreign_key("fk_course_runs_instructor_id_users", "users", ["instructor_id"], ["id"])

    # This only updates rows present when the migration is introduced.  No
    # identity data, enrollments, registrations, or results is touched.
    op.execute(
        sa.text("UPDATE course_runs SET status = CASE WHEN end_date < CURRENT_DATE THEN 'completed' ELSE 'active' END")
    )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.drop_constraint("fk_course_runs_instructor_id_users", type_="foreignkey")
        batch_op.drop_column("status")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
