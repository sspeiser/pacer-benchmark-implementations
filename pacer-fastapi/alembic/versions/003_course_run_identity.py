"""Give course runs identity attributes and a status

Revision ID: 003
Revises: 002
Create Date: 2026-08-09 00:00:00.000000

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
    with op.batch_alter_table("course_runs") as batch:
        batch.add_column(sa.Column("semester", sa.String(20), nullable=True))
        batch.add_column(sa.Column("study_program", sa.String(20), nullable=True))
        batch.add_column(sa.Column("course_level", sa.String(20), nullable=True))
        batch.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("status", sa.String(20), nullable=False, server_default="active"))
        batch.create_foreign_key("fk_course_runs_instructor_id_users", "users", ["instructor_id"], ["id"])

    # Every pre-existing run gets a status that is a pure function of its
    # offering period: Completed once it has ended, otherwise Active. The four
    # identity attributes (semester, study program, course level, instructor)
    # are deliberately left unset — they are entered through the UI afterwards.
    today = date.today().isoformat()
    conn = op.get_bind()
    conn.execute(
        sa.text("UPDATE course_runs SET status = 'completed' WHERE end_date < :today"),
        {"today": today},
    )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch:
        batch.drop_constraint("fk_course_runs_instructor_id_users", type_="foreignkey")
        batch.drop_column("semester")
        batch.drop_column("study_program")
        batch.drop_column("course_level")
        batch.drop_column("instructor_id")
        batch.drop_column("status")
