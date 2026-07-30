"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-07-30 00:00:00.000000
"""
from __future__ import annotations

import logging

from alembic import op
from sqlalchemy import text

logger = logging.getLogger(__name__)

revision: str = "002"
down_revision: str | None = "001"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    bind = op.get_bind()

    # Add percentage column
    bind.execute(text("ALTER TABLE test_results ADD COLUMN percentage NUMERIC"))

    # Convert existing rows
    divisor_map = {1: 60.0, 2: 60.0, 3: 30.0, 4: 60.0, 5: 60.0, 6: 30.0}
    warned: list[int] = []

    rows = bind.execute(
        text("SELECT id, points, test_registration_id FROM test_results WHERE points IS NOT NULL")
    ).fetchall()

    for row in rows:
        result_id = row[0]
        raw_points = row[1]
        reg_id = row[2]

        if not isinstance(raw_points, (int, float)):
            continue

        test_num_row = bind.execute(
            text(
                "SELECT running_number FROM tests WHERE id = ("
                "  SELECT test_id FROM test_registrations WHERE id = :reg_id)"
            ),
            {"reg_id": reg_id},
        ).fetchone()

        if test_num_row is None:
            warned.append(result_id)
            continue

        test_num = int(test_num_row[0])

        if test_num not in divisor_map:
            warned.append(result_id)
            continue

        percentage = float(raw_points) / divisor_map[test_num] * 100.0
        bind.execute(
            text("UPDATE test_results SET percentage = :pct WHERE id = :rid"),
            {"pct": percentage, "rid": result_id},
        )

    if warned:
        logger.warning(
            "Migration skipped (outside known scale): test_result IDs %s",
            warned,
        )

    # Recreate the table without the old `points` column
    bind.execute(text("""
        CREATE TABLE test_results_new (
            id INTEGER PRIMARY KEY,
            test_registration_id INTEGER NOT NULL UNIQUE,
            attended BOOLEAN NOT NULL DEFAULT 0,
            percentage NUMERIC,
            passed BOOLEAN,
            notes TEXT NOT NULL DEFAULT '',
            recorded_at DATETIME NOT NULL,
            recorded_by_id INTEGER NOT NULL,
            FOREIGN KEY (test_registration_id) REFERENCES test_registrations(id),
            FOREIGN KEY (recorded_by_id) REFERENCES users(id)
        )
    """))

    bind.execute(text("""
        INSERT INTO test_results_new
            (id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id)
        SELECT
            id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id
        FROM test_results
    """))

    bind.execute(text("DROP TABLE test_results"))
    bind.execute(text("ALTER TABLE test_results_new RENAME TO test_results"))

    # Recreate the unique index (SQLite doesn't preserve it with table recreation)
    bind.execute(
        text("CREATE UNIQUE INDEX IF NOT EXISTS uq_test_reg_id ON test_results (test_registration_id)")
    )


def downgrade() -> None:
    bind = op.get_bind()

    divisor_map = {1: 60.0, 2: 60.0, 3: 30.0, 4: 60.0, 5: 60.0, 6: 30.0}

    bind.execute(text("""
        CREATE TABLE test_results_new (
            id INTEGER PRIMARY KEY,
            test_registration_id INTEGER NOT NULL UNIQUE,
            attended BOOLEAN NOT NULL DEFAULT 0,
            points INTEGER,
            passed BOOLEAN,
            notes TEXT NOT NULL DEFAULT '',
            recorded_at DATETIME NOT NULL,
            recorded_by_id INTEGER NOT NULL,
            FOREIGN KEY (test_registration_id) REFERENCES test_registrations(id),
            FOREIGN KEY (recorded_by_id) REFERENCES users(id)
        )
    """))

    bind.execute(text("""
        INSERT INTO test_results_new
            (id, test_registration_id, attended, points, passed, notes, recorded_at, recorded_by_id)
        SELECT
            id, test_registration_id, attended, NULL, passed, notes, recorded_at, recorded_by_id
        FROM test_results
    """))

    bind.execute(text("DROP TABLE test_results"))
    bind.execute(text("ALTER TABLE test_results_new RENAME TO test_results"))
    bind.execute(
        text("CREATE UNIQUE INDEX IF NOT EXISTS uq_test_reg_id ON test_results (test_registration_id)")
    )

    # Reverse conversion
    rows = bind.execute(
        text("SELECT id, percentage, test_registration_id FROM test_results WHERE percentage IS NOT NULL")
    ).fetchall()

    for row in rows:
        result_id = row[0]
        pct = row[1]
        reg_id = row[2]

        if pct is None:
            continue
        try:
            pct_f = float(pct)
        except (TypeError, ValueError):
            continue

        test_num_row = bind.execute(
            text(
                "SELECT running_number FROM tests WHERE id = ("
                "  SELECT test_id FROM test_registrations WHERE id = :reg_id)"
            ),
            {"reg_id": reg_id},
        ).fetchone()

        if test_num_row is None:
            continue

        divisor = divisor_map.get(int(test_num_row[0]))
        if divisor is None:
            continue

        points_value = round(pct_f * divisor / 100.0)
        bind.execute(
            text("UPDATE test_results SET points = :pts WHERE id = :rid"),
            {"pts": points_value, "rid": result_id},
        )
