"""Course runs become identity-bearing entities

Revision ID: 003
Revises: 002
Create Date: 2026-01-03 00:00:00.000000

Add semester, study_program, course_level, instructor_id, and status columns
to the course_runs table. Existing runs are assigned a status based on their
end_date relative to now (Completed if ended, Active otherwise). The four
identity attributes are left unset so they show as "Needs review".
"""
from __future__ import annotations

from datetime import date, datetime

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: str | None = "002"
branch_labels: None
depends_on: None


def _parse_date(date_str):
    """Parse a date string to a date object (handles both str and date inputs)."""
    if isinstance(date_str, date):
        return date_str
    return datetime.strptime(str(date_str), "%Y-%m-%d").date()


def upgrade() -> None:
    bind = op.get_bind()

    # Add identity columns (nullable) and status
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.add_column(sa.Column("semester", sa.String(10), nullable=True))
        batch_op.add_column(sa.Column("study_program", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("course_level", sa.String(20), nullable=True))
        batch_op.add_column(
            sa.Column(
                "instructor_id",
                sa.Integer(),
                nullable=True,
            )
        )
        batch_op.add_column(
            sa.Column("status", sa.String(20), server_default="active", nullable=False)
        )

    # Add foreign key for instructor_id using the batch operation (SQLite-compatible)
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.create_foreign_key(
            "fk_course_runs_instructor_id",
            "users",
            ["instructor_id"],
            ["id"],
            ondelete="SET NULL",
        )

    # Assign status to existing runs based on end_date
    # If end_date is in the past, mark as Completed; otherwise Active
    today = date.today()
    course_runs_tbl = sa.table(
        "course_runs",
        sa.column("id"),
        sa.column("end_date"),
        sa.column("status"),
    )

    rows = bind.execute(sa.select(course_runs_tbl.c.id, course_runs_tbl.c.end_date)).fetchall()
    for run_id, end_date_raw in rows:
        # Parse date - SQLite may return string
        end_date = _parse_date(end_date_raw)
        if end_date < today:
            status_val = "completed"
        else:
            status_val = "active"
        bind.execute(
            course_runs_tbl.update()
            .where(course_runs_tbl.c.id == run_id)
            .values({course_runs_tbl.c.status: status_val})
        )

    # semester, study_program, course_level, instructor_id remain NULL
    # This makes every existing run show "Needs review" until an admin fills them


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.drop_constraint("fk_course_runs_instructor_id", type_="foreignkey")
        batch_op.drop_column("status")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
