"""Add identity and status attributes to course runs

Revision ID: 135a4d6e9912
Revises: 002
Create Date: 2026-08-01 22:20:09.304304

A course run gains four identity attributes — semester, study program, course
level and assigned instructor — plus a status. The four identity attributes are
left unset for every pre-existing run: they are real-world facts only a person
can supply, so the migration fabricates none of them and derives none from data
that does not determine it. Every pre-existing run therefore starts flagged as
"Needs review" until a person completes the attributes through the edit form.

The status is assigned by a rule that is a pure function of the run's existing
start/end dates: a run whose scheduled offering period has already ended
(end date before today) becomes Completed, every other run stays Active. The
existing free-text title is untouched. No recorded result, registration,
enrollment or participant is altered in any way.

The migration is idempotent (Alembic tracks applied revisions) and runs
identically against production data, test fixtures, or an empty database.
"""
from __future__ import annotations

from datetime import date
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '135a4d6e9912'
down_revision: Union[str, None] = '002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Batch mode is required on SQLite, which cannot add columns with defaults
    # or foreign keys to an existing table without a full table rebuild.
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.add_column(sa.Column("semester", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("study_program", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("course_level", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("status", sa.String(length=20), nullable=False, server_default="active")
        )
        batch_op.create_foreign_key(
            "fk_course_runs_instructor_id_users", "users", ["instructor_id"], ["id"]
        )

    # Every pre-existing run whose offering period has ended becomes Completed;
    # all others remain Active. The identity attributes stay unset.
    bind = op.get_bind()
    today = date.today().isoformat()
    bind.execute(
        sa.text("UPDATE course_runs SET status = 'completed' WHERE end_date < :today"),
        {"today": today},
    )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.drop_constraint("fk_course_runs_instructor_id_users", type_="foreignkey")
        batch_op.drop_column("status")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
