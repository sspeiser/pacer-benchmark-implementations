"""Convert test_results.points (Integer) to score (Float, percentage).

Revision ID: 002
Revises: 001
Create Date: 2026-07-30

Divisors by test running_number (within a course):
    Test 1 → 60, Test 2 → 60, Test 3 → 30,
    Test 4 → 60, Test 5 → 60, Test 6 → 30

Scores outside the mapped range (test number < 1 or > 6) are left unconverted.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Mapping of test running_number → divisor for conversion
_DIVISORS: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def _table_exists(conn: object, name: str) -> bool:
    """Return True if *name* exists in sqlite_master."""
    rows = conn.execute(
        sa.text("SELECT name FROM sqlite_master WHERE type='table' AND name=:n"),
        {"n": name},
    ).fetchall()
    return len(rows) > 0


def _get_test_running_number(bind: object, test_registration_id: int) -> int | None:
    """Look up the running_number of the test associated with a registration."""
    test_id = bind.execute(
        sa.text("SELECT test_id FROM test_registrations WHERE id = :rid"),
        {"rid": test_registration_id},
    ).scalar()
    if test_id is None:
        return None
    return bind.execute(
        sa.text("SELECT running_number FROM tests WHERE id = :tid"),
        {"tid": test_id},
    ).scalar()


def upgrade() -> None:
    bind = op.get_bind()

    # If the table already has a `score` column, skip (idempotent).
    if _table_exists(bind, "test_results"):
        cols = bind.execute(
            sa.text("PRAGMA table_info(test_results)"),
        ).fetchall()
        col_names = {c[1] for c in cols}
        if "score" in col_names:
            return  # already migrated

    # Reflect the *old* test_results table (has `points` as INTEGER).
    old_tbl = sa.Table(
        "test_results",
        sa.MetaData(),
        sa.Column("id", sa.Integer),
        sa.Column("test_registration_id", sa.Integer, nullable=False),
        sa.Column("attended", sa.Boolean, nullable=False, server_default="0"),
        sa.Column("points", sa.Integer, nullable=True),
        sa.Column("passed", sa.Boolean, nullable=True),
        sa.Column("notes", sa.Text, nullable=False, server_default=""),
        sa.Column("recorded_at", sa.DateTime, nullable=False),
        sa.Column("recorded_by_id", sa.Integer, nullable=False),
    )

    rows = bind.execute(sa.select(old_tbl)).fetchall()

    # Check if tests table exists (needed for divisor lookup).
    has_tests = _table_exists(bind, "tests")

    # Drop old table.
    bind.execute(sa.text("DROP TABLE IF EXISTS test_results"))

    # Create new table with Float `score` column.
    op.create_table(
        "test_results",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("test_registration_id", sa.Integer(), nullable=False),
        sa.Column("attended", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("passed", sa.Boolean(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.Column("recorded_by_id", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("test_registration_id"),
    )

    # Reflect the *new* table so we can insert.
    new_tbl = sa.Table(
        "test_results",
        sa.MetaData(),
        sa.Column("id", sa.Integer),
        sa.Column("test_registration_id", sa.Integer, nullable=False),
        sa.Column("attended", sa.Boolean, nullable=False),
        sa.Column("score", sa.Float, nullable=True),
        sa.Column("passed", sa.Boolean, nullable=True),
        sa.Column("notes", sa.Text, nullable=False),
        sa.Column("recorded_at", sa.DateTime, nullable=False),
        sa.Column("recorded_by_id", sa.Integer, nullable=False),
    )

    insert = sa.insert(new_tbl)

    for row in rows:
        score_val = None
        pts = row[3]  # points column (old name in reflected table)
        if pts is not None and has_tests:
            test_num = _get_test_running_number(bind, row[1])
            if test_num is not None and test_num in _DIVISORS:
                score_val = (pts / _DIVISORS[test_num]) * 100
                print(
                    f"Converted test_result id={row[0]}: "
                    f"points={pts} → score={score_val}"
                )

        bind.execute(
            insert.values(
                id=row[0],
                test_registration_id=row[1],
                attended=bool(row[2]),
                score=score_val,
                passed=row[4],
                notes=str(row[5]) if row[5] else "",
                recorded_at=row[6],
                recorded_by_id=row[7],
            ),
        )


def downgrade() -> None:
    bind = op.get_bind()

    # If old `points` column already exists, skip (idempotent).
    if _table_exists(bind, "test_results"):
        cols = bind.execute(
            sa.text("PRAGMA table_info(test_results)"),
        ).fetchall()
        col_names = {c[1] for c in cols}
        if "points" in col_names:
            return  # already downgraded

    # Drop new table.
    bind.execute(sa.text("DROP TABLE IF EXISTS test_results"))

    # Recreate old table with Integer `points`.
    op.create_table(
        "test_results",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("test_registration_id", sa.Integer(), nullable=False),
        sa.Column("attended", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("points", sa.Integer(), nullable=True),
        sa.Column("passed", sa.Boolean(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.Column("recorded_by_id", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("test_registration_id"),
    )
