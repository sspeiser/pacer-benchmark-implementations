"""Give course runs identity attributes and a status.

A course run gains four identity attributes — ``semester``, ``study_program``,
``course_level`` and ``instructor_id`` — plus a ``status`` (active / completed /
demo).

Existing runs are brought into the new shape without inventing any identity
value: the four identity attributes are left unset (surfaced as "Needs review"
in the UI until a person completes them), and only the status is derived — a run
whose scheduled offering period has already ended becomes ``completed``,
otherwise ``active``. This rule is a pure function of the run's own start/end
dates, so the migration runs identically against production data, fixtures, or
an empty database. Nothing dataset-specific is filled in, and no recorded
result, registration or enrollment is touched.

Revision ID: 003
Revises: 002
Create Date: 2026-07-25 00:00:00.000000

"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime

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


def _parse_date(value: object) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value)
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def upgrade() -> None:
    bind = op.get_bind()

    # Idempotency guard: a second run must change nothing observable.
    if _has_column(bind, "course_runs", "status"):
        return

    op.add_column("course_runs", sa.Column("semester", sa.String(20), nullable=True))
    op.add_column("course_runs", sa.Column("study_program", sa.String(20), nullable=True))
    op.add_column("course_runs", sa.Column("course_level", sa.String(20), nullable=True))
    op.add_column("course_runs", sa.Column("instructor_id", sa.Integer(), nullable=True))
    op.add_column(
        "course_runs",
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
    )

    # Derive the status of every pre-existing run from its own dates.
    today = date.today()
    rows = bind.execute(sa.text("SELECT id, end_date FROM course_runs")).fetchall()
    for row in rows:
        end = _parse_date(row.end_date)
        status = "completed" if (end is not None and end < today) else "active"
        bind.execute(
            sa.text("UPDATE course_runs SET status = :status WHERE id = :id"),
            {"status": status, "id": row.id},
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
