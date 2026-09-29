"""Points to percentage

Converts existing test-result points to percentages using the historical
per-test scale (tests 1,2,4,5 out of 60; tests 3,6 out of 30), then changes
the column from Integer points to Float percentage.

Rows whose test is not numbered 1-6 are left unconverted (no known scale).
Rows that convert to a value outside 0-100 are stored as-is (no clamping).
Both categories are reported for manual review.

Revision ID: 002
Revises: 001
Create Date: 2026-01-01 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_bind = op.get_bind()


def upgrade() -> None:
    bind = _bind

    # Find rows on tests with no known scale *before* converting (they must
    # be left unconverted and surfaced for manual review).
    unmapped = bind.execute(
        sa.text(
            "SELECT r.id AS result_id, tr.id AS registration_id, "
            "t.running_number AS running_number, r.points AS points "
            "FROM test_results r "
            "JOIN test_registrations tr ON tr.id = r.test_registration_id "
            "JOIN tests t ON t.id = tr.test_id "
            "WHERE r.points IS NOT NULL AND (t.running_number < 1 OR t.running_number > 6)"
        )
    ).mappings().all()

    # 1) One-time historical conversion of existing points -> percentage.
    #    Only rows on known test scales (running numbers 1-6) are converted.
    bind.execute(
        sa.text(
            "UPDATE test_results AS r "
            "SET points = CASE t.running_number "
            "  WHEN 1 THEN points * 100.0 / 60 "
            "  WHEN 2 THEN points * 100.0 / 60 "
            "  WHEN 3 THEN points * 100.0 / 30 "
            "  WHEN 4 THEN points * 100.0 / 60 "
            "  WHEN 5 THEN points * 100.0 / 60 "
            "  WHEN 6 THEN points * 100.0 / 30 "
            "END "
            "FROM test_registrations tr JOIN tests t ON t.id = tr.test_id "
            "WHERE r.test_registration_id = tr.id "
            "  AND r.points IS NOT NULL "
            "  AND t.running_number IN (1, 2, 3, 4, 5, 6)"
        )
    )

    # 2) Surface data-quality issues for manual review (no clamping, no guessing).
    for row in unmapped:
        print(
            f"WARNING: test result {row['result_id']} (registration {row['registration_id']}) "
            f"left unconverted: test running number {row['running_number']} has no known "
            f"scale (points={row['points']}). Review by hand."
        )
    out_of_range = bind.execute(
        sa.text(
            "SELECT r.id AS result_id, tr.id AS registration_id, "
            "t.running_number AS running_number, r.points AS points "
            "FROM test_results r "
            "JOIN test_registrations tr ON tr.id = r.test_registration_id "
            "JOIN tests t ON t.id = tr.test_id "
            "WHERE r.points IS NOT NULL AND (r.points < 0 OR r.points > 100)"
        )
    ).mappings().all()
    for row in out_of_range:
        print(
            f"WARNING: test result {row['result_id']} (registration {row['registration_id']}, "
            f"test running number {row['running_number']}) converted to "
            f"{row['points']}, which is outside 0-100. Stored as-is for manual review."
        )

    # 3) Change the column type to Float and rename points -> percentage.
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "points",
            new_column=sa.Column("points", sa.Float(), nullable=True),
            new_column_name="percentage",
        )


def downgrade() -> None:
    # Revert the column and apply the inverse formula for the known scales.
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "UPDATE test_results AS r "
            "SET percentage = CASE t.running_number "
            "  WHEN 1 THEN percentage * 0.6 "
            "  WHEN 2 THEN percentage * 0.6 "
            "  WHEN 3 THEN percentage * 0.3 "
            "  WHEN 4 THEN percentage * 0.6 "
            "  WHEN 5 THEN percentage * 0.6 "
            "  WHEN 6 THEN percentage * 0.3 "
            "END "
            "FROM test_registrations tr JOIN tests t ON t.id = tr.test_id "
            "WHERE r.test_registration_id = tr.id "
            "  AND r.percentage IS NOT NULL "
            "  AND t.running_number IN (1, 2, 3, 4, 5, 6)"
        )
    )
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "percentage",
            new_column=sa.Column("percentage", sa.Integer(), nullable=True),
            new_column_name="points",
        )
