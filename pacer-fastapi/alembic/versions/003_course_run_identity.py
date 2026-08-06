"""Add identity and status fields to course runs."""
from __future__ import annotations
from datetime import date
from typing import Sequence
import sqlalchemy as sa
from alembic import op

revision: str = "003"
down_revision: str | None = "002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | None = None

def upgrade() -> None:
    op.add_column("course_runs", sa.Column("semester", sa.String(20), nullable=True))
    op.add_column("course_runs", sa.Column("study_program", sa.String(20), nullable=True))
    op.add_column("course_runs", sa.Column("course_level", sa.String(20), nullable=True))
    op.add_column("course_runs", sa.Column("instructor_id", sa.Integer(), nullable=True))
    op.add_column("course_runs", sa.Column("status", sa.String(20), nullable=True))
    # Use the migration's execution date, so this is data-independent and repeatable.
    connection = op.get_bind()
    connection.execute(sa.text("UPDATE course_runs SET status = CASE WHEN end_date < :today THEN 'completed' ELSE 'active' END"), {"today": date.today().isoformat()})
    # SQLite requires a batch rebuild to add a foreign key constraint.
    with op.batch_alter_table("course_runs") as batch:
        batch.create_foreign_key("fk_course_runs_instructor", "users", ["instructor_id"], ["id"])
        batch.alter_column("status", nullable=False, server_default="active")

def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch:
        batch.drop_constraint("fk_course_runs_instructor", type_="foreignkey")
    for name in ("status", "instructor_id", "course_level", "study_program", "semester"):
        op.drop_column("course_runs", name)
