"""Points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-08-18 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect, text

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    from app.services.score_migration import migrate_points_to_percentage

    migrate_points_to_percentage(op.get_bind())


def downgrade() -> None:
    # Best effort: re-derive points from the percentage where the historical
    # scale is known. Values that were stored out-of-range or unconverted
    # cannot be reliably reversed.
    from app.services.score_migration import SCALE_BY_TEST_NUMBER

    conn = op.get_bind()
    columns = {c["name"] for c in inspect(conn).get_columns("test_results")}
    if "percentage" not in columns or "points" in columns:
        return

    conn.execute(sa.text("ALTER TABLE test_results ADD COLUMN points INTEGER"))
    rows = conn.execute(
        sa.text(
            """
            SELECT tr.id AS result_id,
                   tr.percentage AS percentage,
                   t.running_number AS test_number
            FROM test_results tr
            JOIN test_registrations reg ON reg.id = tr.test_registration_id
            JOIN tests t ON t.id = reg.test_id
            WHERE tr.percentage IS NOT NULL
            """
        )
    ).fetchall()

    for row in rows:
        divisor = SCALE_BY_TEST_NUMBER.get(row.test_number)
        points = None if divisor is None else int(round(row.percentage * divisor / 100))
        conn.execute(
            sa.text("UPDATE test_results SET points = :points WHERE id = :id"),
            {"points": points, "id": row.result_id},
        )

    conn.execute(sa.text("ALTER TABLE test_results DROP COLUMN percentage"))
