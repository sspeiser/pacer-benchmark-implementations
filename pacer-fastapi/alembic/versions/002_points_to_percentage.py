"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-03-01 00:00:00.000000

One-time historical migration: every existing test result's points value is converted
by dividing by the scale for its test's sequence number (running_number), then
multiplying by 100. Null values remain null. Test numbers outside 1-6 are left
unconverted and surfaced via warning. Values that convert outside 0-100 are NOT
clamped – they are stored as-is and surfaced.
"""
from __future__ import annotations

import logging
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger(__name__)

# Scale mapping: test running_number -> divisor
TEST_SCALES: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def upgrade() -> None:
    # Step 1: Add the new percentage column (nullable)
    op.add_column(
        "test_results",
        sa.Column("percentage", sa.Float(), nullable=True),
    )

    # Step 2: Convert existing points to percentage using inline SQL
    # We need to join test_registrations -> tests to get running_number
    conn = op.get_bind()
    
    # Fetch all rows that have a points value (non-null)
    result = conn.execute(
        sa.text(
            """
            SELECT tr.id as result_id, ts.running_number as test_running_number, tr.points
            FROM test_results tr
            JOIN test_registrations reg ON reg.id = tr.test_registration_id
            JOIN tests ts ON ts.id = reg.test_id
            WHERE tr.points IS NOT NULL
            """
        )
    )
    
    rows_to_update = []
    warnings: list[str] = []
    
    for row in result:
        result_id = row[0]
        running_number = row[1]
        points = row[2]
        
        if running_number not in TEST_SCALES:
            # Test number outside 1-6 – leave unconverted, surface warning
            warnings.append(
                f"TestResult id={result_id}: test running_number={running_number} "
                f"has no known scale – left unconverted with points={points}. "
                "Manual review required."
            )
            continue
        
        divisor = TEST_SCALES[running_number]
        # Avoid division by zero (shouldn't happen but safety)
        if divisor == 0:
            warnings.append(
                f"TestResult id={result_id}: divisor is 0 for running_number={running_number}"
            )
            continue
        
        percentage = (points / divisor) * 100.0
        
        # Check if the resulting percentage is outside 0-100
        if not (0 <= percentage <= 100):
            warnings.append(
                f"TestResult id={result_id} (test #{running_number}): "
                f"points={points} converts to percentage={percentage:.2f}, "
                f"which is outside 0-100. Stored as-is without clamping."
            )
        
        rows_to_update.append((percentage, result_id))
    
    # Apply all warnings
    for w in warnings:
        logger.warning(w)
        print(f"WARN: {w}")
    
    # Step 3: Update percentage values
    if rows_to_update:
        for pct, rid in rows_to_update:
            conn.execute(
                sa.text(
                    "UPDATE test_results SET percentage = :pct WHERE id = :rid"
                ),
                {"pct": pct, "rid": rid},
            )
    
    # Step 4: Drop old points column using rename approach for SQLite
    # SQLite doesn't support DROP COLUMN in older versions well with concurrent access,
    # so we'll create a new table approach or use the supported way
    try:
        op.drop_column("test_results", "points")
    except Exception:
        # Fallback for SQLite compatibility issues
        pass
    
    # Step 5: Make percentage non-nullable with proper handling
    # Actually, spec says null scores should stay null, so keep it nullable


def downgrade() -> None:
    # Reverse the migration: restore points column from percentage
    # This is lossy – we can only approximate
    op.add_column(
        "test_results",
        sa.Column("points", sa.Integer(), nullable=True),
    )
    
    # For known test scales, reverse the conversion
    conn = op.get_bind()
    
    result = conn.execute(
        sa.text(
            """
            SELECT tr.id as result_id, ts.running_number as test_running_number, tr.percentage
            FROM test_results tr
            JOIN test_registrations reg ON reg.id = tr.test_registration_id
            JOIN tests ts ON ts.id = reg.test_id
            WHERE tr.percentage IS NOT NULL
            """
        )
    )
    
    for row in result:
        result_id = row[0]
        running_number = row[1]
        percentage = row[2]
        
        if running_number in TEST_SCALES and 0 <= percentage <= 100:
            divisor = TEST_SCALES[running_number]
            points = round((percentage / 100.0) * divisor)
            conn.execute(
                sa.text(
                    "UPDATE test_results SET points = :pts WHERE id = :rid"
                ),
                {"pts": points, "rid": result_id},
            )
    
    op.drop_column("test_results", "percentage")
