"""Add course run identity attributes

Revision ID: 003
Revises: 002
Create Date: 2026-07-25 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from datetime import datetime

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("course_runs") as batch:
        batch.add_column(sa.Column("semester", sa.String(10), nullable=True))
        batch.add_column(sa.Column("study_program", sa.String(50), nullable=True))
        batch.add_column(sa.Column("course_level", sa.String(50), nullable=True))
        batch.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("status", sa.String(20), nullable=False, server_default="active"))
        batch.create_foreign_key("fk_course_runs_instructor_id", "users", ["instructor_id"], ["id"])

    # Set status based on whether the run has ended
    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            """
            SELECT id, end_date FROM course_runs
            """
        )
    ).fetchall()

    import datetime
    for run_id, end_date in rows:
        if end_date:
            # Parse end_date if it's a string
            if isinstance(end_date, str):
                end_date = datetime.datetime.strptime(end_date, "%Y-%m-%d").date()
            # If end_date is in the past, mark as completed
            if end_date < datetime.date.today():
                conn.execute(
                    sa.text("UPDATE course_runs SET status = :status WHERE id = :id"),
                    {"status": "completed", "id": run_id},
                )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch:
        batch.drop_constraint("fk_course_runs_instructor_id", type_="foreignkey")
        batch.drop_column("instructor_id")
        batch.drop_column("status")
        batch.drop_column("course_level")
        batch.drop_column("study_program")
        batch.drop_column("semester")
