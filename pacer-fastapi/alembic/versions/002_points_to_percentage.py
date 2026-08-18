"""Convert test result points to percentage

Historical test result scores were recorded as unscaled points. The
per-test maximum was tribal knowledge: tests 1, 2, 4 and 5 were graded out
of 60, tests 3 and 6 out of 30. This one-time migration converts every
existing result to a 0-100 percentage:

    percentage = points / scale(test_number) * 100

where test_number is the test's running_number within its course.

Rules honoured here:
- Results with a NULL score stay NULL (never invent a value).
- Results whose test number is outside 1-6 have no known scale and are
  left UNCONVERTED, with a printed warning naming the affected rows.
- Results that convert to a value outside 0-100 are stored as-is (NOT
  clamped) with a printed warning — clamping would silently destroy the
  evidence of a genuine data-quality problem.

The migration is idempotent: if the ``points`` column no longer exists
(we already ran), it is a no-op.

Revision ID: 002
Revises: 001
Create Date: 2026-03-01 00:00:00.000000

"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy import text

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: str | None = "001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Divisor per test sequence number (position within its course).
SCALES: dict[int, float] = {1: 60.0, 2: 60.0, 3: 30.0, 4: 60.0, 5: 60.0, 6: 30.0}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if "test_results" not in inspector.get_table_names():
        return

    columns = {c["name"] for c in inspector.get_columns("test_results")}
    if "points" not in columns:
        # Already converted — safe to run more than once.
        return

    rows = bind.execute(
        text(
            "SELECT tr.id AS result_id, tr.points, t.running_number AS test_number "
            "FROM test_results tr "
            "JOIN test_registrations reg ON reg.id = tr.test_registration_id "
            "LEFT JOIN tests t ON t.id = reg.test_id"
        )
    ).fetchall()

    for row in rows:
        m = row._mapping
        m_points = m["points"]
        if m_points is None:
            continue  # Not yet graded — never invent a value.
        test_number = m["test_number"]
        if test_number not in SCALES:
            print(
                f"WARNING: test_results.id={m['result_id']} has points={m_points} "
                f"on test number {test_number!r}, which has no known scale. "
                "Left unconverted — review manually."
            )
            continue
        percentage = float(m_points) / SCALES[test_number] * 100.0
        if percentage < 0.0 or percentage > 100.0:
            print(
                f"WARNING: test_results.id={m['result_id']} converts to "
                f"{percentage:.4f}% (points={m_points} / test number {test_number}, "
                f"scale {SCALES[test_number]:.0f}). Outside 0-100 — stored as-is, "
                "not clamped. Data-quality issue, review manually."
            )
        bind.execute(
            text("UPDATE test_results SET points = :pct WHERE id = :rid"),
            {"pct": percentage, "rid": m["result_id"]},
        )

    # Rename the column and widen its type to Float for fractional percentages.
    with op.batch_alter_table("test_results") as batch_op:
        batch_op.alter_column(
            "points",
            new_column_name="percentage",
            existing_type=sa.Integer(),
            type_=sa.Float(),
            existing_nullable=True,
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
