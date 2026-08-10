"""Give course runs identity attributes and a status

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
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.add_column(sa.Column("semester", sa.String(50), nullable=True))
        batch_op.add_column(sa.Column("study_program", sa.String(50), nullable=True))
        batch_op.add_column(sa.Column("course_level", sa.String(50), nullable=True))
        batch_op.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("status", sa.String(20), nullable=False, server_default="active")
        )
        batch_op.create_foreign_key(
            "fk_course_runs_instructor_id_users", "users", ["instructor_id"], ["id"]
        )

    # A run whose scheduled offering period has already ended is completed;
    # every other pre-existing run stays active. Identity attributes are left
    # unset — their real values are entered through the edit form afterward.
    conn = op.get_bind()
    conn.execute(
        sa.text("UPDATE course_runs SET status = 'completed' WHERE end_date < :today"),
        {"today": date.today().isoformat()},
    )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.drop_constraint("fk_course_runs_instructor_id_users", type_="foreignkey")
        batch_op.drop_column("status")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
