"""Add identity attributes and status to course runs

Revision ID: 003
Revises: 002
Create Date: 2026-08-01 00:00:00.000000

Adds semester, study_program, course_level, instructor_id, and status columns
to the course_runs table. Every pre-existing run gets a status derived from its
end_date (Completed if ended, Active otherwise). The four identity attributes
are left unset so every existing run starts with Needs review indicators.
"""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from alembic import op
import sqlalchemy as sa

revision = "003"
down_revision = "002"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()

    # Idempotent guard: check if columns already exist.
    inspector = sa.inspect(connection)
    existing_columns = {col["name"] for col in inspector.get_columns("course_runs")}

    if "status" in existing_columns and "semester" in existing_columns:
        return  # Already migrated

    # Add new columns using SQLite batch mode (required for schema changes).
    with op.batch_alter_table("course_runs", schema=None) as batch_op:
        if "semester" not in existing_columns:
            batch_op.add_column(
                sa.Column("semester", sa.String(length=9), nullable=True)
            )
        if "study_program" not in existing_columns:
            batch_op.add_column(
                sa.Column("study_program", sa.String(length=10), nullable=True)
            )
        if "course_level" not in existing_columns:
            batch_op.add_column(
                sa.Column("course_level", sa.String(length=10), nullable=True)
            )
        if "instructor_id" not in existing_columns:
            batch_op.add_column(
                sa.Column("instructor_id", sa.Integer, nullable=True)
            )
        if "status" not in existing_columns:
            batch_op.add_column(
                sa.Column(
                    "status",
                    sa.String(length=20),
                    server_default="active",
                    nullable=False,
                )
            )

    # Update status for pre-existing runs: Completed if end_date is in the past.
    now = datetime.now(tz=ZoneInfo("Europe/Berlin"))
    today = now.date()

    rows = connection.execute(
        sa.text(
            "SELECT id, end_date FROM course_runs"
        )
    ).fetchall()

    for row in rows:
        run_id = row[0]
        end_date_val = row[1]
        # Normalize to date object — SQLite may return string or datetime
        if isinstance(end_date_val, str):
            end_date_val = date.fromisoformat(end_date_val)
        elif isinstance(end_date_val, datetime):
            end_date_val = end_date_val.date()
        if end_date_val < today:
            connection.execute(
                sa.text("UPDATE course_runs SET status = 'completed' WHERE id = :id"),
                {"id": run_id},
            )


def downgrade():
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    existing_columns = {col["name"] for col in inspector.get_columns("course_runs")}

    with op.batch_alter_table("course_runs", schema=None) as batch_op:
        if "status" in existing_columns:
            batch_op.drop_column("status")
        if "instructor_id" in existing_columns:
            batch_op.drop_column("instructor_id")
        if "course_level" in existing_columns:
            batch_op.drop_column("course_level")
        if "study_program" in existing_columns:
            batch_op.drop_column("study_program")
        if "semester" in existing_columns:
            batch_op.drop_column("semester")
