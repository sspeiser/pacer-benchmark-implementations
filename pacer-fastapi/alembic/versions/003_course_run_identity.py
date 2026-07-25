"""Add course run identity attributes

Revision ID: 003
Revises: 002
Create Date: 2026-07-25 00:00:00.000000

"""
from __future__ import annotations

from datetime import date
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.orm import Session

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_columns = {col["name"] for col in inspector.get_columns("course_runs")}

    if "semester" not in existing_columns:
        with op.batch_alter_table("course_runs") as batch_op:
            batch_op.add_column(sa.Column("semester", sa.String(20), nullable=True))

    if "study_program" not in existing_columns:
        with op.batch_alter_table("course_runs") as batch_op:
            batch_op.add_column(sa.Column("study_program", sa.String(50), nullable=True))

    if "course_level" not in existing_columns:
        with op.batch_alter_table("course_runs") as batch_op:
            batch_op.add_column(sa.Column("course_level", sa.String(50), nullable=True))

    if "instructor_id" not in existing_columns:
        with op.batch_alter_table("course_runs") as batch_op:
            batch_op.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))

    if "status" not in existing_columns:
        with op.batch_alter_table("course_runs") as batch_op:
            batch_op.add_column(sa.Column("status", sa.String(20), nullable=False, server_default="active"))

    bind = op.get_bind()
    session = Session(bind=bind)

    try:
        from app.models import CourseRun

        today = date.today()
        for run in session.query(CourseRun).all():
            if run.status is None or run.status == "":
                if run.end_date < today:
                    run.status = "completed"
                else:
                    run.status = "active"

        session.commit()
    finally:
        session.close()


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.drop_column("status")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
