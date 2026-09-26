"""store_scores_as_percentages

Revision ID: db57307514f6
Revises: 001
Create Date: 2026-09-26 14:19:23.986310

Migration converts test result points to percentages (0-100 scale).

Divisor mapping by test running_number:
  Tests 1, 2, 4, 5: divisor = 60
  Tests 3, 6:       divisor = 30

Null scores remain null. Scores for tests outside 1-6 are left unconverted
(and a warning is printed). Out-of-range results after conversion are also
surfaced as warnings rather than being clamped.
"""
from __future__ import annotations

import logging
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

logger = logging.getLogger(__name__)


# revision identifiers, used by Alembic.
revision: str = 'db57307514f6'
down_revision: Union[str, None] = '001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Divisor by test running_number (sequence position within a course)
_DIVISORS: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def _get_table_columns(conn):
    """Get column names for test_results table."""
    from sqlalchemy import inspect as sa_inspect
    insp = sa_inspect(conn)
    return {c["name"] for c in insp.get_columns("test_results")}


def upgrade() -> None:
    conn = op.get_bind()
    
    # Check if migration has already been applied (idempotency)
    columns = _get_table_columns(conn)
    if "percentage" in columns and "points" not in columns:
        logger.info("Migration already applied (percentage column exists, points gone)")
        return
    
    log_lines: list[str] = []
    
    # Step 1: Add new percentage column as REAL (nullable)
    conn.execute(
        sa.text("ALTER TABLE test_results ADD COLUMN percentage REAL")
    )
    
    # Step 2: Convert existing points to percentage based on test's running_number
    # We need a join with test_registrations and tests to get the running_number
    
    rows = conn.execute(
        sa.text("""
            SELECT tr.id, tr.points, t.running_number
            FROM test_results tr
            JOIN test_registrations trg ON tr.test_registration_id = trg.id
            JOIN tests t ON trg.test_id = t.id
        """)
    ).fetchall()
    
    for row in rows:
        result_id, points, running_number = row
        
        if points is None:
            # No score recorded — stays null
            continue
        
        if running_number not in _DIVISORS:
            # Unknown test number — leave unconverted, warn
            msg = (
                f"Test result ID {result_id}: test running_number={running_number} "
                f"has no known divisor. Points={points} left unconverted."
            )
            logger.warning(msg)
            log_lines.append(msg)
            continue
        
        divisor = _DIVISORS[running_number]
        percentage = (points / divisor) * 100.0
        
        # Check if result is outside expected 0-100 range
        if not (0 <= percentage <= 100):
            msg = (
                f"Test result ID {result_id}: converted value {percentage} "
                f"is outside 0-100 range (points={points}, running_number={running_number}). "
                f"Stored without clamping for review."
            )
            logger.warning(msg)
            log_lines.append(msg)
        
        # Update percentage value
        conn.execute(
            sa.text("UPDATE test_results SET percentage = :pct WHERE id = :id"),
            {"pct": percentage, "id": result_id},
        )
    
    # Step 3: Drop old points column
    # SQLite requires recreating the table to drop a column
    conn.execute(sa.text("""
        CREATE TABLE test_results_new (
            id INTEGER NOT NULL, 
            test_registration_id INTEGER NOT NULL, 
            attended BOOLEAN DEFAULT '0' NOT NULL, 
            percentage REAL, 
            passed BOOLEAN, 
            notes TEXT DEFAULT '' NOT NULL, 
            recorded_at DATETIME NOT NULL, 
            recorded_by_id INTEGER NOT NULL, 
            PRIMARY KEY (id), 
            FOREIGN KEY(recorded_by_id) REFERENCES users (id), 
            FOREIGN KEY(test_registration_id) REFERENCES test_registrations (id), 
            UNIQUE (test_registration_id)
        )
    """))
    
    conn.execute(sa.text("""
        INSERT INTO test_results_new 
        SELECT id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id  
        FROM test_results
    """))
    
    conn.execute(sa.text("DROP TABLE test_results"))
    conn.execute(sa.text("ALTER TABLE test_results_new RENAME TO test_results"))
    
    # Summary of any issues found
    if log_lines:
        logger.info("Migration completed with the following warnings:")
        for line in log_lines:
            logger.info(line)


def downgrade() -> None:
    """Reverse: recreate points column from percentage (lossy — can't recover original scale)."""
    conn = op.get_bind()
    
    # Check if already downgraded
    columns = _get_table_columns(conn)
    if "points" in columns and "percentage" not in columns:
        logger.info("Downgrade already applied (points column exists, percentage gone)")
        return
    
    # Add back the points column (best-effort reverse — store integer truncation)
    conn.execute(
        sa.text("ALTER TABLE test_results ADD COLUMN points INTEGER")
    )
    
    # We can't perfectly reverse without knowing original divisors,
    # but we'll set to NULL since we don't know the scale
    # (or try a best-effort for known test numbers)
    rows = conn.execute(
        sa.text("""
            SELECT tr.id, tr.percentage, t.running_number
            FROM test_results tr
            JOIN test_registrations trg ON tr.test_registration_id = trg.id
            JOIN tests t ON trg.test_id = t.id
        """)
    ).fetchall()
    
    for row in rows:
        result_id, percentage, running_number = row
        
        if percentage is None:
            continue
        
        if running_number not in _DIVISORS:
            continue
        
        divisor = _DIVISORS[running_number]
        # Reverse conversion (will lose decimal precision)
        points = round((percentage / 100.0) * divisor)
        
        conn.execute(
            sa.text("UPDATE test_results SET points = :pts WHERE id = :id"),
            {"pts": points, "id": result_id},
        )
    
    # Drop percentage column via table recreation
    conn.execute(sa.text("""
        CREATE TABLE test_results_new (
            id INTEGER NOT NULL, 
            test_registration_id INTEGER NOT NULL, 
            attended BOOLEAN DEFAULT '0' NOT NULL, 
            points INTEGER, 
            passed BOOLEAN, 
            notes TEXT DEFAULT '' NOT NULL, 
            recorded_at DATETIME NOT NULL, 
            recorded_by_id INTEGER NOT NULL, 
            PRIMARY KEY (id), 
            FOREIGN KEY(recorded_by_id) REFERENCES users (id), 
            FOREIGN KEY(test_registration_id) REFERENCES test_registrations (id), 
            UNIQUE (test_registration_id)
        )
    """))
    
    conn.execute(sa.text("""
        INSERT INTO test_results_new 
        SELECT id, test_registration_id, attended, points, passed, notes, recorded_at, recorded_by_id  
        FROM test_results
    """))
    
    conn.execute(sa.text("DROP TABLE test_results"))
    conn.execute(sa.text("ALTER TABLE test_results_new RENAME TO test_results"))
