"""Convert test result points to percentages

Revision ID: 002
Revises: 001
Create Date: 2026-08-08 00:00:00.000000

"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: str | None = "001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Max score ("divisor") per test position within a course. This is the old,
# tribal-knowledge scale that historical points were recorded against.
TEST_SCALES: dict[int, float] = {1: 60.0, 2: 60.0, 3: 30.0, 4: 60.0, 5: 60.0, 6: 30.0}


def _convert_points_to_percentage() -> None:
    """Convert points -> percentage (points / scale * 100) for every result whose
    test has a known scale (running_number 1-6).

    The test number is reached via the result's registration -> test relationship,
    not stored on the result itself.
    """
    bind = op.get_bind()
    for number, scale in TEST_SCALES.items():
        bind.execute(
            sa.text(
                """
                UPDATE test_results
                SET percentage = percentage * 100.0 / :scale
                WHERE percentage IS NOT NULL
                  AND EXISTS (
                      SELECT 1
                      FROM test_registrations
                      JOIN tests ON tests.id = test_registrations.test_id
                      WHERE test_registrations.id = test_results.test_registration_id
                        AND tests.running_number = :number
                  )
                """
            ),
            {"scale": scale, "number": number},
        )


def _warn_problem_rows() -> None:
    """Surface rows the conversion could not handle, or whose converted value is
    outside the valid 0-100 range, for manual review. Never clamp or guess.
    """
    bind = op.get_bind()

    # (a) Results whose test number has no known scale: left unconverted.
    unknown_scale = bind.execute(
        sa.text(
            """
            SELECT tr.id AS result_id, u.email, t.running_number, tr.percentage
            FROM test_results tr
            JOIN test_registrations reg ON reg.id = tr.test_registration_id
            JOIN tests t ON t.id = reg.test_id
            JOIN users u ON u.id = reg.user_id
            WHERE tr.percentage IS NOT NULL
              AND t.running_number NOT IN (1, 2, 3, 4, 5, 6)
            """
        )
    ).fetchall()
    for row in unknown_scale:
        print(
            f"[pacer migration] WARNING: test result id={row.result_id} ({row.email}, "
            f"test #{row.running_number}) has no known scale; "
            f"left unconverted (value={row.percentage}). Review by hand.",
            flush=True,
        )

    # (b) Results whose converted value lies outside 0-100: data-quality problem,
    #     stored as-is, never clamped.
    out_of_range = bind.execute(
        sa.text(
            """
            SELECT tr.id AS result_id, u.email, t.running_number, tr.percentage
            FROM test_results tr
            JOIN test_registrations reg ON reg.id = tr.test_registration_id
            JOIN tests t ON t.id = reg.test_id
            JOIN users u ON u.id = reg.user_id
            WHERE tr.percentage IS NOT NULL
              AND (tr.percentage < 0 OR tr.percentage > 100)
            """
        )
    ).fetchall()
    for row in out_of_range:
        print(
            f"[pacer migration] WARNING: test result id={row.result_id} ({row.email}, "
            f"test #{row.running_number}) converted to {row.percentage}, "
            "which is outside 0-100; stored as-is for manual review.",
            flush=True,
        )


def upgrade() -> None:
    # 1. Rebuild the column as FLOAT (fractional percentages) and rename it to
    #    reflect the new semantics. Existing integer values are copied over.
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "points",
            new_column_name="percentage",
            existing_type=sa.Integer(),
            type_=sa.Float(),
            existing_nullable=True,
        )

    # 2. One-time conversion of pre-existing rows (points / scale * 100).
    _convert_points_to_percentage()

    # 3. Surface rows that could not / should not have been converted.
    _warn_problem_rows()


def downgrade() -> None:
    bind = op.get_bind()

    # Best-effort reversal for known scales (lossy for fractional percentages).
    for number, scale in TEST_SCALES.items():
        bind.execute(
            sa.text(
                """
                UPDATE test_results
                SET percentage = percentage * :scale / 100.0
                WHERE percentage IS NOT NULL
                  AND EXISTS (
                      SELECT 1
                      FROM test_registrations
                      JOIN tests ON tests.id = test_registrations.test_id
                      WHERE test_registrations.id = test_results.test_registration_id
                        AND tests.running_number = :number
                  )
                """
            ),
            {"scale": scale, "number": number},
        )

    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "percentage",
            new_column_name="points",
            existing_type=sa.Float(),
            type_=sa.Integer(),
            existing_nullable=True,
        )
