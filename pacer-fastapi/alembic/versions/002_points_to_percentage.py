"""Convert test result points to a 0-100 percentage

Revision ID: 002
Revises: 001
Create Date: 2026-08-01 00:00:00.000000

The test-result score was a bare integer ("points") whose maximum was tribal
knowledge: tests 1, 2, 4 and 5 were graded out of 60; tests 3 and 6 out of 30.
This migration renames the column to ``percentage``, widens it to a float, and
converts every existing value by dividing by the scale for its test's position
within its course (1-6) and multiplying by 100.

Rows whose test number falls outside 1-6 have no known scale and are left
unconverted, with a warning printed. Rows that convert to a value outside
0-100 are stored as computed and flagged: clamping would destroy the evidence
that the original score was never on the scale it claimed.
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

# Historical maximum score per test position (1-based).
TEST_MAX_POINTS: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def _convert_column(bind: sa.engine.Connection, column: str) -> None:
    """Convert existing values in *column* from points to percentage in place."""
    rows = bind.execute(
        sa.text(
            f"""
            SELECT r.id, r.{column}, t.running_number
            FROM test_results r
            JOIN test_registrations tr ON tr.id = r.test_registration_id
            JOIN tests t ON t.id = tr.test_id
            WHERE r.{column} IS NOT NULL
            """
        )
    ).fetchall()

    for result_id, value, running_number in rows:
        divisor = TEST_MAX_POINTS.get(running_number)
        if divisor is None:
            print(
                "WARNING: test_result id=%s references test number %s outside 1-6; "
                "leaving value unconverted for manual review" % (result_id, running_number)
            )
            continue

        converted = value / divisor * 100
        if converted < 0 or converted > 100:
            print(
                "WARNING: test_result id=%s converts to %s (outside 0-100); "
                "storing as-is - original score was not on the claimed scale"
                % (result_id, converted)
            )
        bind.execute(
            sa.text(f"UPDATE test_results SET {column} = :v WHERE id = :id"),
            {"v": converted, "id": result_id},
        )


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {c["name"] for c in inspector.get_columns("test_results")}

    if "points" in columns:
        # Convert the historical points values first (while the column still
        # has that name), then rename and widen the column in a single table
        # rebuild so the conversion result is stored as a float.
        _convert_column(bind, "points")
        with op.batch_alter_table("test_results") as batch_op:
            batch_op.alter_column(
                "points",
                new_column_name="percentage",
                existing_type=sa.Integer(),
                type_=sa.Float(),
                existing_nullable=True,
                nullable=True,
            )
    elif "percentage" in columns:
        # Already migrated (e.g. the startup fallback ran first). Nothing to do.
        pass
    else:
        raise RuntimeError("test_results has neither a 'points' nor a 'percentage' column")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {c["name"] for c in inspector.get_columns("test_results")}

    if "percentage" not in columns:
        return

    # Reverse the conversion, then rename back. No scale is known for values
    # that were left unconverted or flagged, so they are carried over as-is.
    rows = bind.execute(
        sa.text(
            """
            SELECT r.id, r.percentage, t.running_number
            FROM test_results r
            JOIN test_registrations tr ON tr.id = r.test_registration_id
            JOIN tests t ON t.id = tr.test_id
            WHERE r.percentage IS NOT NULL
            """
        )
    ).fetchall()
    for result_id, value, running_number in rows:
        divisor = TEST_MAX_POINTS.get(running_number)
        if divisor is None:
            continue
        converted = value / 100 * divisor
        bind.execute(
            sa.text("UPDATE test_results SET percentage = :v WHERE id = :id"),
            {"v": converted, "id": result_id},
        )

    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "percentage",
            new_column_name="points",
            existing_type=sa.Float(),
            type_=sa.Integer(),
            existing_nullable=True,
            nullable=True,
        )
