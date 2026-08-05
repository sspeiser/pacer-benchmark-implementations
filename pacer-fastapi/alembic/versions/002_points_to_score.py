"""Convert test result points to percentage score

Revision ID: 002
Revises: 001
Create Date: 2026-03-01 00:00:00.000000

Migration changes the TestResult.points (Integer) column to score (Float).
Existing point values are converted to percentages using per-test divisors:
  Tests 1,2,4,5 → divisor 60
  Tests 3,6     → divisor 30
Scores outside known test numbers or converting to values outside 0-100
are left unconverted and surfaced as warnings (not clamped).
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

# Known divisors per test running_number (position within course)
_TEST_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def _do_add_score_column() -> None:
    """Add the new score column if it doesn't exist."""
    with op.batch_alter_table("test_results", schema=None) as batch_op:
        # Check if score already exists (batch may fail if column exists)
        try:
            batch_op.add_column(sa.Column("score", sa.Float(), nullable=True))
        except Exception:
            pass  # Already exists


def _do_drop_points_column() -> None:
    """Drop the old points column if it exists."""
    with op.batch_alter_table("test_results", schema=None) as batch_op:
        try:
            batch_op.drop_column("points")
        except Exception:
            pass  # Already gone or not present


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)

    # Check if table exists (idempotent on fresh DB)
    if "test_results" not in inspector.get_table_names():
        return

    existing_columns = {col["name"] for col in inspector.get_columns("test_results")}

    # If migration already fully applied: score exists, points gone
    if "score" in existing_columns and "points" not in existing_columns:
        print("Migration 002 already applied. Skipping.")
        return

    # Step 1: Add the new score column (nullable Float) if missing
    if "score" not in existing_columns:
        with op.batch_alter_table("test_results", schema=None) as batch_op:
            batch_op.add_column(sa.Column("score", sa.Float(), nullable=True))

    # Step 2: Convert existing points → score percentages
    rows = conn.execute(
        sa.text("""
            SELECT tr.id, tr.points, t.running_number
            FROM test_results tr
            JOIN test_registrations treg ON treg.id = tr.test_registration_id
            JOIN tests t ON t.id = treg.test_id
        """)
    ).fetchall()

    warned = False
    for row in rows:
        result_id, points, running_number = row

        # Null scores stay null (don't invent values)
        if points is None:
            continue

        # Unknown test number → don't guess, leave unconverted, warn
        divisor = _TEST_DIVISORS.get(running_number)
        if divisor is None:
            print(
                f"WARNING: TestResult id={result_id} references test with "
                f"running_number={running_number} — no known scale, leaving unconverted."
            )
            warned = True
            continue

        # Convert: points / divisor * 100
        percentage = points / divisor * 100.0

        # Out of range means genuine data quality problem — do NOT clamp,
        # do NOT store, leave unconverted
        if percentage < 0 or percentage > 100:
            print(
                f"WARNING: TestResult id={result_id} converts to {percentage}% "
                f"(from points={points}, test #{running_number}) — out of 0-100 range, "
                f"leaving unconverted."
            )
            warned = True
            continue

        conn.execute(
            sa.text("UPDATE test_results SET score = :score_val WHERE id = :result_id").bindparams(
                score_val=percentage, result_id=result_id
            )
        )

    if warned:
        print("See warnings above — some rows were not converted or produced out-of-range values.")

    # Step 3: Drop the old points column
    with op.batch_alter_table("test_results", schema=None) as batch_op:
        batch_op.drop_column("points")


def downgrade() -> None:
    """Reverse: restore the points column from score."""
    conn = op.get_bind()
    inspector = sa.inspect(conn)

    if "test_results" not in inspector.get_table_names():
        return

    existing_columns = {col["name"] for col in inspector.get_columns("test_results")}
    if "points" in existing_columns and "score" not in existing_columns:
        print("Downgrade 002 already applied.")
        return

    # Re-add points column via batch op
    with op.batch_alter_table("test_results", schema=None) as batch_op:
        batch_op.add_column(sa.Column("points", sa.Integer(), nullable=True))

    # Best-effort reverse: score / 100 * divisor → int(points)
    rows = conn.execute(
        sa.text("""
            SELECT tr.id, tr.score, t.running_number
            FROM test_results tr
            JOIN test_registrations treg ON treg.id = tr.test_registration_id
            JOIN tests t ON t.id = treg.test_id
        """)
    ).fetchall()

    for row in rows:
        result_id, score, running_number = row
        if score is None:
            continue
        divisor = _TEST_DIVISORS.get(running_number)
        if divisor is None:
            # Can't reverse unknown test — store as-is rounded
            conn.execute(
                sa.text("UPDATE test_results SET points = :p WHERE id = :id").bindparams(
                    p=int(round(score)), id=result_id
                )
            )
            continue
        # Reverse the percentage
        reversed_points = score / 100.0 * divisor
        conn.execute(
            sa.text("UPDATE test_results SET points = :p WHERE id = :id").bindparams(
                p=int(round(reversed_points)), id=result_id
            )
        )

    # Drop score column
    with op.batch_alter_table("test_results", schema=None) as batch_op:
        batch_op.drop_column("score")
