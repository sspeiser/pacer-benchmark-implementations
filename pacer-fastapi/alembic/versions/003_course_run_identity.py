"""Add identity and status to course runs."""
from __future__ import annotations

from datetime import date
from alembic import op
import sqlalchemy as sa

revision = "003"
down_revision = "002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("course_runs", sa.Column("semester", sa.String(20), nullable=True))
    op.add_column("course_runs", sa.Column("study_program", sa.String(20), nullable=True))
    op.add_column("course_runs", sa.Column("course_level", sa.String(20), nullable=True))
    op.add_column("course_runs", sa.Column("instructor_id", sa.Integer(), nullable=True))
    op.add_column("course_runs", sa.Column("status", sa.String(20), nullable=True))
    with op.batch_alter_table("course_runs") as batch:
        batch.create_foreign_key("fk_course_runs_instructor", "users", ["instructor_id"], ["id"])
    # Date comparison is intentionally data-independent and works for old rows.
    today = date.today().isoformat()
    op.execute(sa.text("UPDATE course_runs SET status = CASE WHEN end_date < :today THEN 'completed' ELSE 'active' END WHERE status IS NULL").bindparams(today=today))


def downgrade() -> None:
    with op.batch_alter_table("course_runs") as batch:
        batch.drop_constraint("fk_course_runs_instructor", type_="foreignkey")
    for name in ("status", "instructor_id", "course_level", "study_program", "semester"):
        op.drop_column("course_runs", name)
