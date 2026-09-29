"""Course runs: identity attributes + status

Revision ID: 003
Revises: 002
Create Date: 2026-09-29 00:00:00.000000

Adds semester, study program, course level, assigned instructor and a status
to course_runs. The four identity attributes start unset (a "Needs review"
state) for every pre-existing run — no value is fabricated or derived. Status
is a pure function of each run's existing end date: "completed" if the
scheduled offering period has already ended, otherwise "active".

Idempotent and safe on old-shape databases. Does not touch recorded results,
registrations, enrollments or participants.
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
    columns = {c["name"] for c in sa.inspect(bind).get_columns("course_runs")}

    new_columns = [
        ("semester", sa.Column("semester", sa.String(length=10), nullable=True)),
        ("study_program", sa.Column("study_program", sa.String(length=20), nullable=True)),
        ("course_level", sa.Column("course_level", sa.String(length=20), nullable=True)),
        ("instructor_id", sa.Column("instructor_id", sa.Integer(), nullable=True)),
        ("status", sa.Column("status", sa.String(length=20), nullable=True)),
    ]

    with op.batch_alter_table("course_runs") as batch:
        for name, column in new_columns:
            if name not in columns:
                batch.add_column(column)
        # FK last: any table rebuild before this would otherwise lose it.
        batch.create_foreign_key(
            "fk_course_runs_instructor_id", "users", ["instructor_id"], ["id"],
            if_not_exists=True,
        )

    # Status is a pure function of the run's existing end date. This is
    # re-evaluated unconditionally, so re-running the migration changes
    # nothing observable (same dates -> same status).
    bind.execute(
        sa.text(
            "UPDATE course_runs "
            "SET status = CASE WHEN end_date < :today THEN 'completed' ELSE 'active' END"
        ),
        {"today": date.today().isoformat()},
    )
    # Defensive: never leave a run without a status.
    bind.execute(sa.text("UPDATE course_runs SET status = 'active' WHERE status IS NULL"))


def downgrade() -> None:
    bind = op.get_bind()
    columns = {c["name"] for c in sa.inspect(bind).get_columns("course_runs")}

    with op.batch_alter_table("course_runs") as batch:
        if "instructor_id" in columns:
            batch.drop_constraint("fk_course_runs_instructor_id", type_="foreignkey")
        for column in ("status", "instructor_id", "course_level", "study_program", "semester"):
            if column in columns:
                batch.drop_column(column)
