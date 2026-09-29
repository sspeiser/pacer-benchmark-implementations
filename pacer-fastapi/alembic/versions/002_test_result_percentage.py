"""Test results: points -> percentage

Revision ID: 002
Revises: 001
Create Date: 2026-03-15 00:00:00.000000

One-time historical migration: every existing test result's points value is
converted to a percentage (0-100) by dividing by the scale for its test's
running number. Results with a NULL score stay NULL. Results whose test
number has no known scale are left unconverted and reported. Values that
convert outside 0-100 are stored as-is (no clamping) and reported.

Idempotent: running it again is a no-op (guarded by column inspection) and
works against a database that already holds test results.
"""
from __future__ import annotations

from typing import Any, Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Legacy point scale per test number (test's running_number within its course).
_TEST_DIVISORS: dict[int, int] = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def upgrade() -> None:
    bind = op.get_bind()
    columns = {c["name"] for c in sa.inspect(bind).get_columns("test_results")}

    # Idempotency guard: already migrated (column renamed, points gone).
    if "percentage" in columns and "points" not in columns:
        return

    values: dict[int, float] = {}
    warnings: list[str] = []

    old_value_column = "points" if "points" in columns else "percentage"
    rows = bind.execute(
        sa.text(
            "SELECT tr.id, tr." + old_value_column + " AS old_value, t.running_number "
            "FROM test_results tr "
            "JOIN test_registrations reg ON reg.id = tr.test_registration_id "
            "JOIN tests t ON t.id = reg.test_id"
        )
    ).fetchall()

    for result_id, old_value, running_number in rows:
        if old_value is None:
            continue  # never invented a score; stays null
        divisor = _TEST_DIVISORS.get(int(running_number))
        if divisor is None:
            warnings.append(
                f"test_results.id={result_id}: test number {running_number} has no "
                "known scale; value {old} left unconverted — review manually.".format(old=old_value)
            )
            continue
        pct = float(old_value) / divisor * 100
        if not 0.0 <= pct <= 100.0:
            warnings.append(
                f"test_results.id={result_id}: {old_value} points on scale {divisor} "
                f"converts to {pct}, which is outside 0-100; stored as-is — review manually."
            )
        values[result_id] = pct

    with op.batch_alter_table("test_results") as batch:
        if "percentage" not in columns:
            batch.add_column(sa.Column("percentage", sa.Float(), nullable=True))
        if "points" in columns:
            batch.drop_column("points")

    # Only touch rows that still have no percentage (idempotent for partial states).
    for result_id, pct in values.items():
        bind.execute(
            sa.text("UPDATE test_results SET percentage = :pct WHERE id = :id AND percentage IS NULL"),
            {"pct": pct, "id": result_id},
        )

    for warning in warnings:
        print(f"WARNING (test result migration): {warning}")


def downgrade() -> None:
    bind = op.get_bind()
    columns = {c["name"] for c in sa.inspect(bind).get_columns("test_results")}

    if "points" in columns and "percentage" not in columns:
        return

    values: dict[int, Any] = {}
    rows = bind.execute(
        sa.text(
            "SELECT tr.id, tr.percentage, t.running_number "
            "FROM test_results tr "
            "JOIN test_registrations reg ON reg.id = tr.test_registration_id "
            "JOIN tests t ON t.id = reg.test_id"
        )
    ).fetchall()

    for result_id, pct, running_number in rows:
        if pct is None:
            values[result_id] = None
            continue
        divisor = _TEST_DIVISORS.get(int(running_number))
        if divisor is None or not 0.0 <= float(pct) <= 100.0:
            values[result_id] = None  # cannot faithfully back-convert
            continue
        values[result_id] = round(float(pct) / 100 * divisor)

    with op.batch_alter_table("test_results") as batch:
        batch.add_column(sa.Column("points", sa.Integer(), nullable=True))
        batch.drop_column("percentage")

    for result_id, old in values.items():
        bind.execute(
            sa.text("UPDATE test_results SET points = :old WHERE id = :id AND points IS NULL"),
            {"old": old, "id": result_id},
        )
