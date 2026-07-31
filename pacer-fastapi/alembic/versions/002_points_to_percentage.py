"""Convert test results from points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-07-31 00:00:00.000000

One-time historical migration: every existing test result's points value is
converted by dividing by the scale for its test's running_number (sequence
within the course), then multiplying by 100 to produce a percentage.

Test number -> divisor mapping:
    Tests 1, 2, 4, 5: divisor 60
    Tests 3, 6:        divisor 30

The column is renamed from 'points' (Integer) to 'score' (Float).

This migration is idempotent — running it on a database that already has
the new schema is a no-op.
"""
from __future__ import annotations

import logging
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

logger = logging.getLogger(__name__)

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Divisor map: test running_number -> max points for that test
_TEST_DIVISORS: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def upgrade() -> None:
    """Convert points to percentage scores and rename the column."""

    bind = op.get_bind()

    # ---- Step 1: Check if migration already applied ----
    inspector = sa.inspect(bind)
    columns = {col["name"] for col in inspector.get_columns("test_results")}

    if "score" in columns and "points" not in columns:
        logger.info("Migration already applied (score column exists). Skipping.")
        return

    warnings: list[str] = []

    # ---- Step 2: Convert data before schema change ----
    if "points" in columns:
        # Read all test results with non-null points and their test running_number
        rows = bind.execute(
            sa.text("""
                SELECT tr.id AS result_id,
                       CAST(tr.points AS REAL) AS old_points,
                       t.running_number
                FROM test_results tr
                JOIN test_registrations teg ON teg.id = tr.test_registration_id
                JOIN tests t ON t.id = teg.test_id
                WHERE tr.points IS NOT NULL
            """)
        ).fetchall()

        # Build list of (result_id, converted_score) for known test numbers
        updates: list[tuple[int, float]] = []
        for result_id, old_points, running_number in rows:
            divisor = _TEST_DIVISORS.get(running_number)
            if divisor is None:
                warning = (
                    f"WARNING: test_result id={result_id} belongs to test "
                    f"running_number={running_number} which has no known divisor. "
                    f"Row left unconverted (points={old_points})."
                )
                logger.warning(warning)
                warnings.append(warning)
                continue

            new_score = float(old_points) / divisor * 100.0

            if new_score < 0 or new_score > 100:
                warning = (
                    f"WARNING: test_result id={result_id} converts to {new_score}% "
                    f"(points={old_points}, divisor={divisor}) — value outside 0-100. "
                    f"Not clamped."
                )
                logger.warning(warning)
                warnings.append(warning)

            updates.append((result_id, new_score))

        # Write converted values back to points column using CAST for type safety
        for result_id, new_score in updates:
            bind.execute(
                sa.text("UPDATE test_results SET points = CAST(:score AS REAL) WHERE id = :id"),
                {"score": new_score, "id": result_id},
            )
        bind.execute(sa.text("COMMIT"))

    # ---- Step 3: Schema change (add score column as Float, copy data, drop points) ----
    op.add_column(
        "test_results",
        sa.Column("score", sa.Float(), nullable=True),
    )

    if "points" in columns:
        bind.execute(sa.text("UPDATE test_results SET score = CAST(points AS REAL)"))
        bind.execute(sa.text("COMMIT"))
        op.drop_column("test_results", "points")

    if warnings:
        logger.info(f"Migration completed with {len(warnings)} warning(s). Review logs above.")
    else:
        logger.info("Migration completed successfully. All rows converted.")


def downgrade() -> None:
    """Revert percentage scores back to points column name and type."""
    op.add_column(
        "test_results",
        sa.Column("points", sa.Integer(), nullable=True),
    )
    bind = op.get_bind()
    bind.execute(sa.text("UPDATE test_results SET points = CAST(score AS INTEGER)"))
    bind.execute(sa.text("COMMIT"))
    op.drop_column("test_results", "score")
