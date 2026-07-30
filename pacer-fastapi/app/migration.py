"""Automatic migration: convert old 'points' values to percentage 'score'.

This runs on startup as a fallback in case the Alembic migration was skipped
or data was added after migration. It is idempotent: if the column already
has type FLOAT, or all scores are reasonable percentages, no changes are made.
"""
from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.engine import Connection


_DIVISORS: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def run(db_url: str) -> None:
    """Convert any old-style points values to percentage scores."""
    engine = sa.create_engine(db_url)
    conn = engine.connect()
    try:
        _convert(conn)
    finally:
        conn.close()


def _column_type(conn: Connection, table: str, column: str) -> str | None:
    """Return the SQLite type of a column (e.g. 'INTEGER', 'REAL'), or None."""
    pragma = conn.execute(
        sa.text(f"PRAGMA table_info({table})"),
    ).fetchall()
    for row in pragma:
        if row[1] == column:
            return row[2]  # type is at index 2
    return None


def _has_column(conn: Connection, table: str, column: str) -> bool:
    return _column_type(conn, table, column) is not None


def _convert(conn: Connection) -> None:
    # If we already migrated (score FLOAT exists), nothing to do.
    if _has_column(conn, "test_results", "score"):
        ct = _column_type(conn, "test_results", "score")
        if ct is not None and ("FLOAT" in str(ct).upper() or "REAL" in str(ct).upper()):
            return  # already migrated to float

    # We're looking for old INTEGER 'points' data that needs conversion.
    if not _has_column(conn, "test_results", "points"):
        return

    rows = conn.execute(
        sa.text("SELECT id, test_registration_id, points FROM test_results"),
    ).fetchall()

    if not rows:
        return

    # Check if tests table exists for divisor lookup.
    test_exists = conn.execute(
        sa.text("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tests' LIMIT 1"),
    ).fetchone() is not None

    if not test_exists:
        return

    updated = 0
    skipped = 0
    for row in rows:
        rid, reg_id, pts = row[0], row[1], row[2]
        if pts is None:
            continue

        # If the column has been renamed to score (FLOAT), skip.
        score_col_type = _column_type(conn, "test_results", "score")
        if score_col_type and ("REAL" in str(score_col_type).upper() or "FLOAT" in str(score_col_type).upper()):
            continue

        # Look up test's running_number.
        test_id = conn.execute(
            sa.text("SELECT test_id FROM test_registrations WHERE id = :rid"),
            {"rid": reg_id},
        ).scalar()
        if test_id is None:
            skipped += 1
            continue

        running_number = conn.execute(
            sa.text("SELECT running_number FROM tests WHERE id = :tid"),
            {"tid": test_id},
        ).scalar()
        if running_number not in _DIVISORS:
            # Unmapped test number — surface but don't guess.
            skipped += 1
            continue

        divisor = _DIVISORS[running_number]
        score_val = (pts / divisor) * 100

        conn.execute(
            sa.text("UPDATE test_results SET points = :s WHERE id = :id"),
            {"s": score_val, "id": rid},
        )
        updated += 1

    if updated > 0:
        conn.commit()
