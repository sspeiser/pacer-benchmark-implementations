"""convert test scores from points to percentages

Revision ID: 8d7658628ebd
Revises: 001
Create Date: 2026-09-26 12:08:40.481605

"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '8d7658628ebd'
down_revision: str | None = '001'
branch_labels: str | Sequence[str, None] = None
depends_on: str | Sequence[str, None] = None

# Divisor mapping: test running_number -> max points for that test
DIVISOR_MAP: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def upgrade() -> None:
    op.add_column('test_results', sa.Column('score', sa.Float(), nullable=True))

    conn = op.get_bind()

    # Build table objects for direct access
    metadata = sa.MetaData()
    test_results_table = sa.Table(
        'test_results', metadata,
        sa.Column('id', sa.Integer),
        sa.Column('test_registration_id', sa.Integer),
        sa.Column('points', sa.Integer),
        sa.Column('score', sa.Float()),
        sa.Column('passed', sa.Boolean),
    )

    test_registrations_table = sa.Table(
        'test_registrations', metadata,
        sa.Column('id', sa.Integer),
        sa.Column('test_id', sa.Integer),
    )

    tests_table = sa.Table(
        'tests', metadata,
        sa.Column('id', sa.Integer),
        sa.Column('running_number', sa.Integer),
    )

    # Map test_id -> running_number using SQLAlchemy select (parameterized)
    results_rows = conn.execute(
        sa.select(tests_table.c.id, tests_table.c.running_number)
    ).fetchall()
    test_num_map: dict[int, int] = {row[0]: row[1] for row in results_rows}

    # Select all test_results that have non-null points using SQLAlchemy select
    rows = conn.execute(
        sa.select(test_results_table.c.id, test_results_table.c.test_registration_id, test_results_table.c.points)
        .where(test_results_table.c.points.isnot(None))
    ).fetchall()

    for res_id, reg_id, points in rows:
        # Look up running_number via registration -> test using SQLAlchemy select (parameterized)
        reg_result = conn.execute(
            sa.select(test_registrations_table.c.test_id)
            .where(test_registrations_table.c.id == reg_id)
        ).fetchone()
        if reg_result is None:
            continue

        test_id = reg_result[0]
        running_number = test_num_map.get(test_id)

        # Convert points to percentage using the appropriate divisor for this test
        score = None
        if running_number in DIVISOR_MAP and points is not None:
            divisor = DIVISOR_MAP[running_number]
            pct = (points / divisor) * 100.0
            if 0 <= pct <= 100:
                score = round(pct, 1)

        # Only update rows that need changing to avoid unnecessary writes
        if score is not None or points is not None:
            conn.execute(
                sa.update(test_results_table)
                .where(test_results_table.c.id == res_id)
                .values(score=score)
            )

        # For successfully converted rows, clear points 
        if score is not None:
            conn.execute(
                sa.update(test_results_table)
                .where(test_results_table.c.id == res_id)
                .values(points=None)
            )


def downgrade() -> None:
    op.drop_column('test_results', 'score')
