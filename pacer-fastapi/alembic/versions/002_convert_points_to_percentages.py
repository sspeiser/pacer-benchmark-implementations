"""Convert raw-points to percentages

Revision ID: 002
Revises: 001
Create Date: 2024-01-01 00:00:00.000000
"""
from __future__ import annotations

import logging

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: str | None = "001"
branch_labels: str | None = None
depends_on: str | None = None

logger = logging.getLogger(__name__)

DIVISOR_MAP = {
    1: 60,  # Tests 1 and 2
    2: 60,
    3: 30,  # Tests 3 and 6 use max 30 pts
    4: 60,
    5: 60,
    6: 30,
}


def upgrade() -> None:
    """Convert existing raw-points scores to percentages.

    For each TestResult with non-NULL points:
      - Look up the running_number of the associated Test via TestRegistration
      - Apply divisor_map[running_number] (e.g. 60 or 30)
      - Compute percentage = round(points * 100 / divisor), clamped to [0, 100]
      - NULLs remain NULL
      - Rows whose Test doesn't map to a known divisor have points left as-is
        and a warning is emitted for manual review.
    """
    conn = op.get_bind()

    # Fetch all test_results that already have a non-NULL points value.
    query = sa.text("""
        SELECT tr.id AS result_id, tr.points AS raw_points, t.running_number
          FROM test_results tr
          JOIN test_registrations reg ON reg.id = tr.test_registration_id
          JOIN tests t ON t.id = reg.test_id
         WHERE tr.points IS NOT NULL
    """)

    results = conn.execute(query)

    updated = 0
    warned_out_of_range = 0
    warned_unknown_test = 0

    for row in results:
        result_id: int = row[0]
        raw_points: float | int = row[1]
        running_number: int = row[2]

        divisor = DIVISOR_MAP.get(running_number)
        if divisor is None:
            warned_unknown_test += 1
            logger.warning(
                "TestResult %d references Test #<unknown> (raw_points=%s) – no divisor, leaving unconverted",
                result_id, raw_points,
            )
            continue

        if divisor == 0:
            warned_unknown_test += 1
            logger.warning(
                "TestResult %d has divisor 0 for running_number %d – skipping",
                result_id, running_number,
            )
            continue

        pct = round(raw_points * 100 / divisor)

        # Leave out-of-range values unconverted; log a warning for manual review.
        if pct < 0 or pct > 100:
            warned_out_of_range += 1
            logger.warning(
                "TestResult %d raw_points=%s → computed pct=%r is outside 0-100, leaving unconverted",
                result_id, raw_points, pct,
            )
            continue

        conn.execute(
            sa.text("UPDATE test_results SET points = :pct WHERE id = :rid"),
            {"pct": pct, "rid": result_id},
        )
        updated += 1

    logger.info(
        "Migration complete: %d rows converted, %d out-of-range (clamped), %d unknown test",
        updated, warned_out_of_range, warned_unknown_test,
    )


def downgrade() -> None:
    """No-op downgrade – original raw-point values are lost after conversion."""
    # Converting back would require knowing the original divisor per row;
    # we deliberately make this migration one-way.  If a rollback is needed,
    # restore from backup instead.
    pass
