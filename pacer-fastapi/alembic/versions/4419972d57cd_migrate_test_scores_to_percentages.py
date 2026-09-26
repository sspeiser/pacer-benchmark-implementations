"""migrate_test_scores_to_percentages

Revision ID: 4419972d57cd
Revises: 001
Create Date: 2026-09-26 09:46:06.507733

Converts raw points in test_results to 0–100 percentages.

Divisor mapping by Test.running_number:
  Tests 1, 2, 4, 5 → max 60 points (divisor 60)
  Tests 3, 6       → max 30 points (divisor 30)

Out-of-range results (< 0 or > computed 100%) are NOT clamped — they remain
unchanged and a warning is logged for manual review.
"""

from __future__ import annotations

import logging

from alembic import op
import sqlalchemy as sa
from typing import Sequence, Union

logger = logging.getLogger("alembic.migration")

# Divisor lookup: Test.running_number → max_points (used to compute percentage)
DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

# revision identifiers, used by Alembic.
revision: str = "4419972d57cd"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _convert_scores(bind):
    """Core conversion logic — reads rows via join and updates percentages in-place."""
    meta = sa.MetaData()
    test_results = sa.Table(
        "test_results", meta,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("test_registration_id", sa.Integer, nullable=False),
        sa.Column("points", sa.Integer),  # nullable — holds raw points → percentages
    )
    test_registrations = sa.Table(
        "test_registrations", meta,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("test_id", sa.Integer, nullable=False),
    )
    tests = sa.Table(
        "tests", meta,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("running_number", sa.Integer, nullable=False),
    )

    joined = (
        sa.select(test_results.c.points, test_results.c.id, tests.c.running_number)
        .select_from(
            test_results
            .join(test_registrations, test_results.c.test_registration_id == test_registrations.c.id)
            .join(tests, test_registrations.c.test_id == tests.c.id)
        )
    )

    rows = bind.execute(joined).fetchall()

    converted_count = 0
    skipped_null = 0
    skipped_out_of_range = 0

    for points_value, result_id, running_number in rows:
        # Always leave NULL scores alone
        if points_value is None:
            skipped_null += 1
            continue

        divisor = DIVISORS.get(running_number)
        if divisor is None:
            logger.warning(
                "test_results id=%s: test running_number %d has no divisor "
                "mapping — score left unchanged for manual review",
                result_id, running_number,
            )
            skipped_out_of_range += 1
            continue

        pct = round((points_value / divisor) * 100)

        # Reject (don't clamp) out-of-range results
        if not (0 <= pct <= 100):
            logger.warning(
                "test_results id=%s: %d points / %d = %d%% is out of range "
                "— score left unchanged for manual review",
                result_id, points_value, divisor, pct,
            )
            skipped_out_of_range += 1
            continue

        bind.execute(
            test_results.update()
            .where(test_results.c.id == result_id)
            .values(points=pct)
        )
        converted_count += 1

    logger.info(
        "Score conversion: %d converted, %d NULL (skipped), %d out-of-range (skipped for review)",
        converted_count, skipped_null, skipped_out_of_range,
    )


def upgrade() -> None:
    bind = op.get_bind()
    _convert_scores(bind)


def downgrade() -> None:
    """Reverse percentages back to raw points.

    This is approximate (rounding loss). For production rollbacks, restore from backup.
    """
    bind = op.get_bind()

    meta = sa.MetaData()
    test_results = sa.Table(
        "test_results", meta,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("points", sa.Integer),  # currently holds percentage values
    )

    # Re-join to get divisors again for reverse calculation
    test_registrations = sa.Table(
        "test_registrations", meta,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("test_id", sa.Integer, nullable=False),
    )
    tests = sa.Table(
        "tests", meta,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("running_number", sa.Integer, nullable=False),
    )

    joined = (
        sa.select(test_results.c.points, test_results.c.id, tests.c.running_number)
        .select_from(
            test_results
            .join(test_registrations, test_results.c.test_registration_id == test_registrations.c.id)
            .join(tests, test_registrations.c.test_id == tests.c.id)
        )
    )

    rows = bind.execute(joined).fetchall()

    for pct_value, result_id, running_number in rows:
        if pct_value is None:
            continue

        divisor = DIVISORS.get(running_number)
        if divisor is None:
            logger.warning(
                "test_results id=%s: test running_number %d has no divisor — skip downgrade",
                result_id, running_number,
            )
            continue

        # Reverse: approximate points = round(pct / 100 * divisor)
        approx_points = round((pct_value / 100) * divisor)
        bind.execute(
            test_results.update()
            .where(test_results.c.id == result_id)
            .values(points=approx_points)
        )

    logger.info("Score downgrade complete (approximate — rounding loss may apply)")
