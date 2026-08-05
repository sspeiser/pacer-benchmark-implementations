"""Store test-result scores as percentages.

Revision ID: 002
Revises: 001
Create Date: 2026-08-05 00:00:00.000000
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Renaming before converting retains unknown-scale values verbatim for manual
    # review instead of discarding the original evidence.
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "points",
            new_column_name="percentage",
            existing_type=sa.Integer(),
            type_=sa.Float(),
            existing_nullable=True,
        )

    bind = op.get_bind()
    test_number = """
        (SELECT tests.running_number
         FROM test_registrations
         JOIN tests ON tests.id = test_registrations.test_id
         WHERE test_registrations.id = test_results.test_registration_id)
    """
    bind.execute(
        sa.text(
            f"""
            UPDATE test_results
            SET percentage = CASE {test_number}
                WHEN 1 THEN percentage / 60.0 * 100.0
                WHEN 2 THEN percentage / 60.0 * 100.0
                WHEN 3 THEN percentage / 30.0 * 100.0
                WHEN 4 THEN percentage / 60.0 * 100.0
                WHEN 5 THEN percentage / 60.0 * 100.0
                WHEN 6 THEN percentage / 30.0 * 100.0
                ELSE percentage
            END
            WHERE percentage IS NOT NULL
              AND {test_number} IN (1, 2, 3, 4, 5, 6)
            """
        )
    )

    # Make exceptional historical rows conspicuous.  Their values are retained:
    # unknown test numbers are not guessed, and out-of-range conversions are not
    # clamped.
    exceptions = bind.execute(
        sa.text(
            f"""
            SELECT test_results.id, {test_number} AS test_number, test_results.percentage
            FROM test_results
            WHERE test_results.percentage IS NOT NULL
              AND (
                  {test_number} IS NULL
                  OR {test_number} NOT IN (1, 2, 3, 4, 5, 6)
                  OR test_results.percentage < 0
                  OR test_results.percentage > 100
              )
            """
        )
    ).all()
    for result_id, number, percentage in exceptions:
        print(
            "WARNING: test result "
            f"{result_id} has {'an unknown test number' if number is None or number not in range(1, 7) else 'an out-of-range percentage'} "
            f"({number!r}, {percentage!r}); retained for manual review."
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
