"""Store test-result scores as percentages.

Revision ID: 002_test_result_percentage
Revises: 001
Create Date: 2026-08-05
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "002_test_result_percentage"
down_revision = "001"
branch_labels = None
depends_on = None


# These were the historical point scales.  This is intentionally kept in the
# migration rather than in application code: scores entered after this revision
# are already percentages.
DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def upgrade() -> None:
    # Renaming preserves unknown-scale scores verbatim, as required for manual
    # review, before known historical scores are converted below.
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "points",
            new_column_name="percentage",
            existing_type=sa.Integer(),
            type_=sa.Float(),
            existing_nullable=True,
        )

    connection = op.get_bind()
    rows = connection.execute(
        sa.text(
            """
            SELECT test_results.id, test_results.percentage, tests.running_number
            FROM test_results
            JOIN test_registrations
              ON test_registrations.id = test_results.test_registration_id
            JOIN tests ON tests.id = test_registrations.test_id
            WHERE test_results.percentage IS NOT NULL
            """
        )
    ).all()
    for result_id, points, test_number in rows:
        divisor = DIVISORS.get(test_number)
        if divisor is None:
            print(
                f"WARNING: test_results row {result_id} has test number "
                f"{test_number}; its score was not converted."
            )
            continue

        percentage = points / divisor * 100
        connection.execute(
            sa.text("UPDATE test_results SET percentage = :percentage WHERE id = :id"),
            {"percentage": percentage, "id": result_id},
        )
        if not 0 <= percentage <= 100:
            print(
                f"WARNING: test_results row {result_id} converted to "
                f"{percentage}, outside the valid 0-100 percentage range."
            )


def downgrade() -> None:
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "percentage",
            new_column_name="points",
            existing_type=sa.Float(),
            type_=sa.Integer(),
            existing_nullable=True,
        )
