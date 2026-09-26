"""Give course runs identity attributes and status

Revision ID: 003
Revises: 002
Create Date: 2026-01-15 00:00:00.000000

Adds semester, study_program, course_level, instructor_id, and status columns
to the course_runs table. Sets status based on whether end_date has passed.
Leaves identity attributes unset (NULL) — the UI will fill them in.
"""
from __future__ import annotations

from datetime import date

import sqlalchemy as sa
from alembic import op

revision: str = "003"
down_revision: str = "002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    
    # Check if columns already exist (idempotent)
    insp = sa.inspect(bind)
    existing_columns = {c["name"] for c in insp.get_columns("course_runs")}
    
    with op.batch_alter_table("course_runs") as batch_op:
        if "semester" not in existing_columns:
            batch_op.add_column(sa.Column("semester", sa.Text(), nullable=True))
        if "study_program" not in existing_columns:
            batch_op.add_column(sa.Column("study_program", sa.String(20), nullable=True))
        if "course_level" not in existing_columns:
            batch_op.add_column(sa.Column("course_level", sa.String(10), nullable=True))
        if "instructor_id" not in existing_columns:
            batch_op.add_column(sa.Column("instructor_id", sa.Integer(), nullable=True))
        if "status" not in existing_columns:
            batch_op.add_column(sa.Column("status", sa.String(20), nullable=True))
        
        # Add FK constraint for instructor_id
        insp_after = sa.inspect(bind)
        fks = insp.get_foreign_keys("course_runs")
        fk_names = {fk["name"] for fk in fks if fk.get("name")}
        if "fk_course_runs_instructor" not in fk_names:
            batch_op.create_foreign_key(
                "fk_course_runs_instructor",
                "users",
                ["instructor_id"],
                ["id"],
                ondelete="SET NULL",
            )
    
    # Set default status based on whether end_date has passed
    today = date.today()
    
    conn = op.get_bind()
    conn.execute(
        sa.text(
            "UPDATE course_runs SET status = CASE "
            "WHEN end_date < :today THEN 'completed' "
            "ELSE 'active' END "
            "WHERE status IS NULL"
        ),
        {"today": str(today)},
    )


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch_op:
        batch_op.drop_constraint("fk_course_runs_instructor", type_="foreignkey")
        for col_name in ["semester", "study_program", "course_level", "instructor_id", "status"]:
            try:
                batch_op.drop_column(col_name)
            except Exception:
                pass
