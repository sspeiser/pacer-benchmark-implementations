"""Convert test result points to percentage (0-100)

Revision ID: 002
Revises: 001
Create Date: 2026-01-02 00:00:00.000000
"""
from __future__ import annotations

import logging
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

log = logging.getLogger(__name__)

DIVISORS: dict[int, int] = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def upgrade() -> None:
    # Check if migration needed
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    try:
        columns = {col["name"] for col in inspector.get_columns("test_results")}
    except sa.exc.NoSuchTableError:
        return

    if "score" in columns or "points" not in columns:
        return  # Already done or no points column

    # Get raw DBAPI cursor for positional parameter support
    cursor = _get_cursor(bind)
    if cursor is None:
        raise RuntimeError("Cannot get database cursor for migration")

    try:
        _run_migration(cursor)
    except Exception:
        # Don't leave partial state - Alembic will handle rollback
        raise


def _get_cursor(bind):
    """Get a raw DBAPI cursor from the Alembic bind object."""
    # Try different approaches based on SQLAlchemy connection type
    
    # Attempt 1: direct connection
    if hasattr(bind, 'connection') and bind.connection is not None:
        try:
            return bind.connection.cursor()
        except Exception:
            pass
    
    # Attempt 2: raw_connection (for ConnectionContext)
    if hasattr(bind, 'raw_connection'):
        try:
            return bind.raw_connection().cursor()
        except Exception:
            pass
    
    # Attempt 3: Engine.connect pattern
    if hasattr(bind, 'connect'):
        try:
            inner = bind.connect()
            cursor = inner.connection.cursor()
            return cursor
        except Exception:
            if hasattr(inner, 'close'):
                try:
                    inner.close()
                except Exception:
                    pass
            # fallback: use the engine directly
            pass
    
    return None


def _run_migration(cur):
    """Execute the migration using a raw DBAPI cursor."""
    warnings: list[str] = []

    # Step 1: Build registration → test running_number mapping
    cur.execute("""
        SELECT tr.id AS reg_id, t.running_number
        FROM test_registrations tr
        JOIN tests t ON tr.test_id = t.id
    """)
    reg_map = {row[0]: row[1] for row in cur.fetchall()}

    # Step 2: Read all existing test_results data  
    cur.execute("PRAGMA table_info(test_results)")
    col_defs = cur.fetchall()
    col_names = [c[1] for c in col_defs]
    
    points_idx = col_names.index("points") if "points" in col_names else None

    cur.execute("SELECT * FROM test_results")
    all_rows = cur.fetchall()

    # Step 3: Convert each row
    converted_rows: list[list[int | float | str | None]] = []
    
    for row in all_rows:
        old_dict = {col_names[i]: row[i] for i in range(len(col_names))}
        new_dict: dict[str, int | float | str | bool | None] = {}
        
        for cn in col_names:
            if cn == "points" and points_idx is not None:
                val = old_dict[cn]
                reg_id = old_dict.get("test_registration_id")
                
                if val is not None:
                    running_num = reg_map.get(reg_id)
                    divisor = DIVISORS.get(running_num) if running_num is not None else None
                    
                    if divisor is None:
                        warnings.append(
                            f"Registration {reg_id} (test #{running_num}): "
                            f"no known divisor for points={val}"
                        )
                        new_dict["score"] = float(val)
                    else:
                        pct = val / divisor * 100.0
                        if pct < 0 or pct > 100:
                            warnings.append(
                                f"Registration {reg_id} (test #{running_num}): "
                                f"points={val} → {pct}%, outside [0,100]"
                            )
                        new_dict["score"] = pct
                else:
                    new_dict["score"] = None
            else:
                new_dict[cn] = old_dict[cn]

        converted_rows.append(new_dict)

    # Log warnings
    for w in warnings:
        print(f"  WARNING: {w}")
        log.warning(w)

    # Step 4: Recreate table with 'score' column
    
    # Drop named indexes
    _drop_indexes_cursor(cur)
    
    # Rename old table
    cur.execute("ALTER TABLE test_results RENAME TO _test_results_old")
    
    # Create new table structure  
    cur.execute("""
        CREATE TABLE test_results (
            id INTEGER PRIMARY KEY,
            test_registration_id INTEGER NOT NULL,
            attended INTEGER NOT NULL DEFAULT 0,
            score REAL,
            passed BOOLEAN,
            notes TEXT NOT NULL DEFAULT '',
            recorded_at DATETIME NOT NULL,
            recorded_by_id INTEGER NOT NULL,
            FOREIGN KEY (recorded_by_id) REFERENCES users(id),
            FOREIGN KEY (test_registration_id) REFERENCES test_registrations(id),
            UNIQUE (test_registration_id)
        )
    """)

    # Insert converted data (new column order: score replaces points)
    new_cols = ["score" if c == "points" else c for c in col_names]
    cols_str = ", ".join(new_cols)
    placeholders = ", ".join(["?"] * len(new_cols))
    
    for row_dict in converted_rows:
        values = tuple(row_dict.get(cn) for cn in new_cols)
        cur.execute(
            f"INSERT INTO test_results ({cols_str}) VALUES ({placeholders})",
            values
        )

    # Drop temp table
    try:
        cur.execute("DROP TABLE IF EXISTS _test_results_old")
    except Exception:
        pass


def _drop_indexes_cursor(cur):
    """Drop all named indexes on test_results using raw cursor."""
    try:
        cur.execute("PRAGMA index_list(test_results)")
        for idx in cur.fetchall():
            idx_name = idx[1] if len(idx) > 1 else None
            if idx_name and not idx_name.startswith("sqlite_"):
                try:
                    cur.execute(f'DROP INDEX "{idx_name}"')
                except Exception:
                    pass
    except Exception:
        pass


def downgrade() -> None:
    """Revert score back to points column (integer)."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    try:
        columns = {col["name"] for col in inspector.get_columns("test_results")}
    except sa.exc.NoSuchTableError:
        return

    if "points" in columns:
        return  # Already has points column

    _revert_to_points()


def _revert_to_points():
    """Revert the score REAL column back to points INTEGER."""
    cur = _get_cursor(op.get_bind())
    if cur is None:
        raise RuntimeError("Cannot get cursor for downgrade")
    
    try:
        # Drop indexes via Alembic op (easier than raw cursor)
        drop_indexes_via_op()

        cur.execute("ALTER TABLE test_results RENAME TO _tr_tmp")
        cur.execute("""
            CREATE TABLE test_results (
                id INTEGER PRIMARY KEY,
                test_registration_id INTEGER NOT NULL,
                attended INTEGER NOT NULL DEFAULT 0,
                points INTEGER,
                passed BOOLEAN,
                notes TEXT NOT NULL DEFAULT '',
                recorded_at DATETIME NOT NULL,
                recorded_by_id INTEGER NOT NULL,
                FOREIGN KEY (recorded_by_id) REFERENCES users(id),
                FOREIGN KEY (test_registration_id) REFERENCES test_registrations(id),
                UNIQUE (test_registration_id)
            )
        """)

        # Copy data with ROUND(score) → integer
        cur.execute("""
            INSERT INTO test_results
            SELECT id, test_registration_id, attended,
                   CAST(ROUND(score) AS INTEGER),
                   passed, notes, recorded_at, recorded_by_id
            FROM _tr_tmp
        """)

        try:
            cur.execute("DROP TABLE IF EXISTS _tr_tmp")
        except Exception:
            pass
    finally:
        cur.close()


def drop_indexes_via_op():
    """Drop all named indexes on test_results using Alembic op."""
    try:
        idx_result = op.execute(sa.text("PRAGMA index_list(test_results)"))
        if idx_result:
            for idx in idx_result.fetchall():
                idx_name = idx[1] if len(idx) > 1 else None
                if idx_name and not idx_name.startswith("sqlite_"):
                    try:
                        op.execute(sa.text(f'DROP INDEX "{idx_name}"'))
                    except Exception:
                        pass
    except Exception:
        pass
