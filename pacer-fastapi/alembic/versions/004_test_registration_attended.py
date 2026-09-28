"""add attended column to test_registrations

Revision ID: 004_add_test_registration_attended
Revises: 003_course_run_identity
Create Date: 2025-01-01 00:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "004"
down_revision: str | None = "003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "test_registrations",
        sa.Column("attended", sa.Boolean(), nullable=True),
    )

    # Backfill: any registration that already has a TestResult with attended=True
    # should have its new column set accordingly. Registrations without results
    # or with attended=False/NULL stay NULL (same as "not yet graded").
    op.execute(
        """
        UPDATE test_registrations
        SET attended = test_results.attended
        FROM test_results
        WHERE test_registrations.id = test_results.test_registration_id
          AND test_results.attended IS NOT NULL
        """
    )

    # Remove the old column — attendance now lives on TestRegistration only.
    with op.batch_alter_table("test_results") as batch:
        batch.drop_column("attended")


def downgrade() -> None:
    with op.batch_alter_table("test_results") as batch:
        batch.add_column(
            sa.Column(
                "attended", sa.Boolean(), nullable=False, server_default=sa.text("false")
            ),
        )
    # Restore attended in test_results from test_registrations.attended
    op.execute(
        """
        UPDATE test_results
        SET attended = test_registrations.attended
        FROM test_registrations
        WHERE test_results.test_registration_id = test_registrations.id
          AND test_registrations.attended IS NOT NULL
        """
    )
    op.drop_column("test_registrations", "attended")
