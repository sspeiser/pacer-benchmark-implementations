"""Course runs become identity-bearing entities

Revision ID: 003
Revises: 002
Create Date: 2026-08-02 00:00:00.000000

Course runs gain four identity attributes (semester, study program, course
level, assigned instructor) and a status. Pre-existing runs are given a status
that is a pure function of their existing start/end dates - Completed when the
scheduled offering period has already ended, otherwise Active - while the four
identity attributes are left unset so they surface as "Needs review" until a
person fills them in through the edit form. Nothing else is fabricated or
derived, and no recorded result, registration, enrollment or participant is
altered.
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
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {c["name"] for c in inspector.get_columns("course_runs")}

    added_status = False
    with op.batch_alter_table("course_runs") as batch_op:
        if "semester" not in columns:
            batch_op.add_column(sa.Column("semester", sa.String(10), nullable=True))
        if "study_program" not in columns:
            batch_op.add_column(sa.Column("study_program", sa.String(20), nullable=True))
        if "course_level" not in columns:
            batch_op.add_column(sa.Column("course_level", sa.String(20), nullable=True))
        if "instructor_id" not in columns:
            batch_op.add_column(
                sa.Column(
                    "instructor_id",
                    sa.Integer(),
                    sa.ForeignKey("users.id", name="fk_course_runs_instructor_id"),
                    nullable=True,
                )
            )
        if "status" not in columns:
            batch_op.add_column(
                sa.Column("status", sa.String(20), nullable=False, server_default="active")
            )
            added_status = True

    if added_status:
        # A run whose scheduled offering period has already ended is Completed;
        # every other run is Active. The four identity attributes stay unset.
        bind.execute(
            sa.text(
                "UPDATE course_runs SET status = :completed "
                "WHERE status = :active AND end_date < :today"
            ),
            {"completed": "completed", "active": "active", "today": date.today().isoformat()},
        )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.drop_column("status")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
