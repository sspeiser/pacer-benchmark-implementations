"""Add course run identity fields and status

Revision ID: 003
Revises: 002_test_result_percentage
Create Date: 2026-08-01 00:00:00.000000

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: str | None = "002_test_result_percentage"
branch_labels: str | list[str] | None = None
depends_on: str | list[str] | None = None


def upgrade() -> None:
    # Add new columns to course_runs table

    with op.batch_alter_table("course_runs") as batch:
        # Semester (nullable - existing runs will be set in production or via UI)
        batch.add_column(sa.Column(
            "semester", sa.String(20), nullable=True, server_default=None
        ))

        # Study program (nullable - existing runs will be empty until set)
        batch.add_column(sa.Column(
            "study_program", sa.String(20), nullable=True, server_default=None
        ))

        # Course level (nullable - existing runs will be empty until set)
        batch.add_column(sa.Column(
            "course_level", sa.String(20), nullable=True, server_default=None
        ))

        # Instructor ID (nullable FK to users table)
        batch.add_column(sa.Column(
            "instructor_id", sa.Integer(),
            ForeignKey("users.id"), nullable=True, index=False
        ))

        # Status with default value for existing runs
        batch.add_column(sa.Column(
            "status", sa.String(20), nullable=False, server_default="active"
        ))


def downgrade() -> None:
    """Drop all new columns in reverse order of creation."""
    with op.batch_alter_table("course_runs") as batch:
        # Drop status first (depends on other fields)
        batch.drop_column("status")

        # Then instructor_id, study_program, semester, course_level
        batch.drop_column("instructor_id")
        batch.drop_column("study_program")
        batch.drop_column("course_level")
