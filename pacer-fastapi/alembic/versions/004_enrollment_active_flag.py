"""Track active enrollments for move support

Adds is_active column to course_run_enrollments so that moving a participant
from one run to another can deactivate the old enrollment without deleting it,
preserving test result history for cross-run aggregation.

Revision ID: 004
Revises: 003
Create Date: 2026-08-04 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "004"
down_revision: Union[str, None] = "003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_columns(table: str) -> set[str]:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    return {col["name"] for col in insp.get_columns(table)}


def upgrade() -> None:
    existing = _existing_columns("course_run_enrollments")

    with op.batch_alter_table("course_run_enrollments") as batch:
        if "is_active" not in existing:
            # Nullable so pre-existing rows are NULL (treated as active).
            # New enrollments default to True at the Python/model layer.
            batch.add_column(
                sa.Column("is_active", sa.Boolean(), nullable=True)
            )


def downgrade() -> None:
    with op.batch_alter_table("course_run_enrollments") as batch:
        batch.drop_column("is_active")
