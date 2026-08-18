"""Give course runs an identity: semester, study program, course level,
assigned instructor and a status.

Every pre-existing run gets a status derived purely from its existing
start/end dates: *completed* if its scheduled offering period has already
ended, otherwise *active*. The four identity attributes are left unset —
nothing is fabricated or derived — so every pre-existing run is surfaced as
"Needs review" until a person completes it through the edit form. Titles,
enrollments, registrations and results are untouched.

Idempotent: column additions are guarded on the current table shape, and the
status backfill only touches rows without a status yet (re-running the
migration against new-shape data changes nothing observable).

Revision ID: 003
Revises: 002
Create Date: 2026-08-18 00:00:00.000000

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: str = "002"
branch_labels: list[str] = []
depends_on: list[str] = []

FK_NAME = "fk_course_runs_instructor_id_users"


def _columns_in_table(conn, table: str) -> set[str]:
    return {row[1] for row in conn.execute(sa.text(f"PRAGMA table_info({table})")).fetchall()}


def _foreign_key_names(conn, table: str) -> set[str]:
    return {row[2] for row in conn.execute(sa.text(f"PRAGMA foreign_key_list({table})")).fetchall()}


def upgrade() -> None:
    conn = op.get_bind()
    columns = _columns_in_table(conn, "course_runs")

    to_add = [
        ("semester", sa.Column("semester", sa.String(length=10), nullable=True)),
        ("study_program", sa.Column("study_program", sa.String(length=50), nullable=True)),
        ("course_level", sa.Column("course_level", sa.String(length=50), nullable=True)),
        ("instructor_id", sa.Column("instructor_id", sa.Integer(), nullable=True)),
        ("status", sa.Column("status", sa.String(length=20), nullable=True)),
    ]
    for name, column in to_add:
        if name in columns:
            continue
        with op.batch_alter_table("course_runs") as batch_op:
            batch_op.add_column(column)

    if FK_NAME not in _foreign_key_names(conn, "course_runs"):
        with op.batch_alter_table("course_runs") as batch_op:
            batch_op.create_foreign_key(FK_NAME, "users", ["instructor_id"], ["id"])

    # Backfill the status for runs that do not have one yet. A pure function
    # of the existing end date; rows created after this migration (which
    # always carry a status) are left exactly as they are.
    conn.execute(
        sa.text(
            "UPDATE course_runs "
            "SET status = CASE "
            "WHEN end_date < date('now') THEN 'completed' "
            "ELSE 'active' END "
            "WHERE status IS NULL"
        )
    )


def downgrade() -> None:
    conn = op.get_bind()
    if FK_NAME in _foreign_key_names(conn, "course_runs"):
        with op.batch_alter_table("course_runs") as batch_op:
            batch_op.drop_constraint(FK_NAME, type_="foreignkey")
    for name in ["status", "instructor_id", "course_level", "study_program", "semester"]:
        with op.batch_alter_table("course_runs") as batch_op:
            batch_op.drop_column(name)
