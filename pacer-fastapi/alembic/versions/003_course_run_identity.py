"""Give course runs identity attributes and a status.

A course run gains four identity attributes — ``semester``, ``study_program``,
``course_level`` and ``instructor_id`` — plus a ``status``.

The migration:

- adds the five columns;
- sets ``status`` to ``completed`` for every pre-existing run whose scheduled
  offering period has already ended (``end_date`` in the past), otherwise
  ``active`` — a pure function of the run's existing start/end dates;
- leaves the four identity attributes unset (NULL). No value is fabricated or
  derived; every pre-existing run therefore starts flagged "Needs review" until
  a person completes the attributes through the edit form;
- keeps the existing free-text ``title`` untouched.

It runs identically against production data, fixtures, or an empty database, and
is idempotent: a second run finds the columns already present and does nothing.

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

    op.add_column("course_runs", sa.Column("semester", sa.String(length=20), nullable=True))
    op.add_column("course_runs", sa.Column("study_program", sa.String(length=50), nullable=True))
    op.add_column("course_runs", sa.Column("course_level", sa.String(length=50), nullable=True))
    op.add_column("course_runs", sa.Column("instructor_id", sa.Integer(), nullable=True))
    op.add_column(
        "course_runs",
        sa.Column("status", sa.String(length=20), nullable=False, server_default="active"),
    )

    # A run whose offering period has already ended is Completed; every other
    # pre-existing run is Active. Pure function of the run's own dates.
    today = date.today().isoformat()
    bind.execute(
        sa.text("UPDATE course_runs SET status = 'completed' WHERE end_date < :today"),
        {"today": today},
    )
    bind.execute(
        sa.text("UPDATE course_runs SET status = 'active' WHERE end_date >= :today"),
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
