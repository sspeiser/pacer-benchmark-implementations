"""Give course runs identity attributes and a status.

Adds the identity attributes (semester, study program, course level, assigned
instructor) and a status to every course run. The identity attributes are left
unset — the migration fabricates no value and derives none from data that does
not determine it, so every pre-existing run starts flagged "Needs review" until
a person completes the attributes through the edit form.

Status is a pure function of the run's existing dates: a run whose scheduled
offering period has already ended (its end date is in the past) becomes
``completed``; every other run becomes ``active``. No recorded result,
registration, enrollment or participant is touched.

The migration is idempotent: if the ``status`` column already exists there is
nothing to do, so a second run changes nothing observable. It runs identically
against production data, test fixtures, or an empty database.

Revision ID: 003
Revises: 002
Create Date: 2026-07-25 00:00:00.000000

"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: str | None = "002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_column(bind: sa.engine.Connection, table: str, column: str) -> bool:
    inspector = sa.inspect(bind)
    return column in {col["name"] for col in inspector.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()

    # Idempotency guard: if a previous run already produced the new shape, there
    # is nothing to do.
    if _has_column(bind, "course_runs", "status"):
        return

    op.add_column("course_runs", sa.Column("semester", sa.String(20), nullable=True))
    op.add_column("course_runs", sa.Column("study_program", sa.String(20), nullable=True))
    op.add_column("course_runs", sa.Column("course_level", sa.String(20), nullable=True))
    # Plain column, no inline FK: SQLite cannot ALTER-add a constraint. The
    # relationship is declared in the model; SQLite does not enforce the FK.
    op.add_column("course_runs", sa.Column("instructor_id", sa.Integer(), nullable=True))
    op.add_column(
        "course_runs",
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
    )

    # A run whose offering period has already ended is Completed; every other
    # run is Active. Pure function of the run's own dates.
    today = date.today().isoformat()
    bind.execute(
        sa.text("UPDATE course_runs SET status = 'completed' WHERE end_date < :today"),
        {"today": today},
    )


def downgrade() -> None:
    bind = op.get_bind()
    if not _has_column(bind, "course_runs", "status"):
        return

    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.drop_column("status")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
