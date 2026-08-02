"""Course runs become identity-bearing, addressable entities

Revision ID: 003
Revises: 002
Create Date: 2026-08-02 00:00:00.000000

Adds the four identity attributes (semester, study program, course level,
assigned instructor) and a status to ``course_runs``.

Every pre-existing run is given a status of *Completed* if its scheduled
offering period has already ended (end date before today), otherwise
*Active* — a rule that is a pure function of the run's existing dates and
tied to no particular dataset. The four identity attributes are left unset:
the migration fabricates no value and derives none from data that does not
determine it. Those attributes are completed afterwards through the UI, which
is what clears the **Needs review** indicator on the course-run list.

The migration is idempotent: it only acts when the ``status`` column is
absent (i.e. the table is still in the old shape), so running it a second
time changes nothing observable.
"""
from __future__ import annotations

import datetime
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

    if "status" in columns:
        # Already migrated (a re-run, or the startup fallback created the
        # column). Nothing to do — this is what makes the migration idempotent.
        return

    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.add_column(sa.Column("semester", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("study_program", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("course_level", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("status", sa.String(20), nullable=False, server_default="active")
        )
        batch_op.create_foreign_key(
            "fk_course_runs_instructor_id", "users", ["instructor_id"], ["id"]
        )

    # The new column defaults to 'active' for existing rows; mark the runs
    # whose offering period has already ended as completed. Pure function of
    # the run's own end date, so it runs identically against any dataset.
    bind.execute(
        sa.text(
            "UPDATE course_runs SET status = 'completed' "
            "WHERE status = 'active' AND end_date < :today"
        ),
        {"today": datetime.date.today()},
    )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.drop_constraint("fk_course_runs_instructor_id", type_="foreignkey")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("status")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
