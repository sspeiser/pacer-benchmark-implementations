"""Add identity attributes and status to course runs

Revision ID: 003
Revises: 002
Create Date: 2026-08-01 00:00:00.000000

Adds semester, study_program, course_level, instructor_id, and status columns
to the course_runs table. Sets existing runs to 'completed' if their end_date
has passed, otherwise 'active'. Leaves identity attributes unset (NULL).
"""

from alembic import op
import sqlalchemy as sa
from datetime import date

revision = "003"
down_revision = "002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Use batch mode for SQLite compatibility
    with op.batch_alter_table("course_runs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("semester", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("study_program", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("course_level", sa.String(20), nullable=True))
        batch_op.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("status", sa.String(20), nullable=False, server_default="active"))
        batch_op.create_foreign_key(
            "fk_course_runs_instructor_id_users",
            "users",
            ["instructor_id"],
            ["id"],
        )

    # Set status based on end_date: completed if past, active otherwise
    conn = op.get_bind()
    today = date.today()
    rows = conn.execute(
        sa.text("SELECT id, end_date FROM course_runs")
    ).fetchall()
    for row in rows:
        end_date_val = row[1]  # end_date
        if end_date_val is not None:
            # SQLite may return date as string via raw SQL
            if isinstance(end_date_val, str):
                try:
                    end_date_val = date.fromisoformat(end_date_val)
                except ValueError:
                    pass
            if end_date_val < today:
                conn.execute(
                    sa.text("UPDATE course_runs SET status = 'completed' WHERE id = :id"),
                    {"id": row[0]},
                )


def downgrade() -> None:
    with op.batch_alter_table("course_runs", schema=None) as batch_op:
        batch_op.drop_column("status")
        batch_op.drop_constraint("fk_course_runs_instructor_id_users", type_="foreignkey")
        batch_op.drop_column("instructor_id")
        batch_op.drop_column("course_level")
        batch_op.drop_column("study_program")
        batch_op.drop_column("semester")
