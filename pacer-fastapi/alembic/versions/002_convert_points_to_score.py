"""convert points to percentage score

Revision ID: 002
Revises: 001
Create Date: 2026-07-26 00:00:00.000000

Convert the ``points`` column on ``test_results`` (bare integer) into a
``score`` column (float, 0-100 percentage).  Existing rows are converted
using the per-test divisor table (tests 1,2,4,5 → /60×100; tests 3,6 →
/30×100).  Rows whose test-number has no known divisor or that produce a
value outside 0-100 are left in-place and surfaced as warnings.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: str | None = "001"
branch_labels: str | list[str] | None = None
depends_on: str | list[str] | None = None

# ── per-test divisor map ────────────────────────────────────────────
_DIVISORS: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def _migration_already_applied(connection: sa.Connection) -> bool:
    """Return True when the ``score`` column already exists (idempotency guard)."""
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(connection)
    columns = {c["name"] for c in inspector.get_columns("test_results")}
    return "score" in columns


def upgrade() -> None:
    conn = op.get_bind()

    # Skip if already applied
    if _migration_already_applied(conn):
        return

    # ── read existing rows together with test running_number ────────
    rows = conn.execute(
        sa.text(
            """\
            SELECT tr.id,
                   tr.test_registration_id,
                   tr.attended,
                   tr.points,
                   tr.passed,
                   tr.notes,
                   tr.recorded_at,
                   tr.recorded_by_id,
                   t.running_number
              FROM test_results tr
              JOIN test_registrations reg ON reg.id = tr.test_registration_id
              JOIN tests t ON t.id = reg.test_id
            """
        )
    ).fetchall()

    # ── drop old table and create new one with ``score`` column ────
    op.drop_table("test_results")

    op.create_table(
        "test_results",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("test_registration_id", sa.Integer(), nullable=False, unique=True),
        sa.Column("attended", sa.Boolean(), server_default="0"),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("passed", sa.Boolean(), nullable=True),
        sa.Column("notes", sa.Text(), server_default=""),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.Column("recorded_by_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["recorded_by_id"], ["users.id"]
        ),
        sa.ForeignKeyConstraint(
            ["test_registration_id"], ["test_registrations.id"]
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    # ── insert converted rows ──────────────────────────────────────
    insert_stmt = sa.text(
        """\
        INSERT INTO test_results
            (id, test_registration_id, attended, score, passed, notes, recorded_at, recorded_by_id)
        VALUES (:id, :test_registration_id, :attended, :score, :passed, :notes, :recorded_at, :recorded_by_id)
        """
    )

    for row in rows:
        (
            rid,
            treg_id,
            attended,
            points,
            passed,
            notes,
            recorded_at,
            recorded_by_id,
            running_number,
        ) = row

        if points is None:
            # Null stays null
            score_value = None
        else:
            divisor = _DIVISORS.get(running_number)
            if divisor is None:
                # Unknown test number — store raw value and warn
                print(
                    f"WARNING: TestResult {rid} belongs to test #{running_number} "
                    f"which has no known scale — left unconverted (raw={points})"
                )
                score_value = float(points)
            else:
                converted = points / divisor * 100.0
                if converted < 0 or converted > 100:
                    print(
                        f"WARNING: TestResult {rid} converts to {converted}% "
                        f"(outside 0-100; raw points={points}, test=#{running_number})"
                    )
                score_value = converted

        conn.execute(
            insert_stmt,
            {
                "id": rid,
                "test_registration_id": treg_id,
                "attended": attended,
                "score": score_value,
                "passed": passed,
                "notes": notes,
                "recorded_at": recorded_at,
                "recorded_by_id": recorded_by_id,
            },
        )

    # ── mark conversion as done (for startup-time safety net) ──────
    try:
        conn.execute(
            sa.text(
                """\
                CREATE TABLE IF NOT EXISTS migration_flags (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
        )
        conn.execute(
            sa.text(
                """\
                INSERT OR IGNORE INTO migration_flags (key, value)
                VALUES ('points_to_score_converted', '1')
                """
            )
        )
        conn.commit()
    except Exception:
        pass  # Non-critical flag


def downgrade() -> None:
    conn = op.get_bind()

    # If old schema is already in place, skip
    if not _migration_already_applied(conn):
        return

    # Read current rows
    rows = conn.execute(
        sa.text(
            """\
            SELECT id, test_registration_id, attended, score, passed, notes,
                   recorded_at, recorded_by_id
              FROM test_results
            """
        )
    ).fetchall()

    op.drop_table("test_results")

    # Recreate with ``points`` column (Integer)
    op.create_table(
        "test_results",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("test_registration_id", sa.Integer(), nullable=False, unique=True),
        sa.Column("attended", sa.Boolean(), server_default="0"),
        sa.Column("points", sa.Integer(), nullable=True),
        sa.Column("passed", sa.Boolean(), nullable=True),
        sa.Column("notes", sa.Text(), server_default=""),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.Column("recorded_by_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["recorded_by_id"], ["users.id"]
        ),
        sa.ForeignKeyConstraint(
            ["test_registration_id"], ["test_registrations.id"]
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    # Insert rows back — cast float score to int for points
    insert_stmt = sa.text(
        """\
        INSERT INTO test_results
            (id, test_registration_id, attended, points, passed, notes, recorded_at, recorded_by_id)
        VALUES (:id, :test_registration_id, :attended, :points, :passed, :notes, :recorded_at, :recorded_by_id)
        """
    )

    for row in rows:
        conn.execute(
            insert_stmt,
            {
                "id": row[0],
                "test_registration_id": row[1],
                "attended": row[2],
                "points": int(row[3]) if row[3] is not None else None,
                "passed": row[4],
                "notes": row[5],
                "recorded_at": row[6],
                "recorded_by_id": row[7],
            },
        )
