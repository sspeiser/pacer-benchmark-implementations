"""Convert test result points to percentage

Revision ID: 002
Revises: 001
Create Date: 2026-08-01 00:00:00.000000

Converts the `points` column on `test_results` to a `percentage` column (Float).
Each existing points value is divided by the scale for its test's running_number,
then multiplied by 100:
  - Tests 1, 2, 4, 5: divisor = 60
  - Tests 3, 6: divisor = 30
  - Tests outside 1-6 or out-of-range results: left unconverted with a warning.
"""

from alembic import op
import sqlalchemy as sa

revision = "002"
down_revision = "001"
branch_labels = None
depends_on = None

# Divisor lookup: test running_number -> max points
SCALE_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}

# Column indices for the query result:
# (result_id, test_registration_id, attended, points/percentage, passed,
#  notes, recorded_at, recorded_by_id, running_number)
_IDX_RESULT_ID = 0
_IDX_TEST_REG_ID = 1
_IDX_ATTENDED = 2
_IDX_SCORE = 3          # points during upgrade, percentage during downgrade
_IDX_PASSED = 4
_IDX_NOTES = 5
_IDX_RECORDED_AT = 6
_IDX_RECORDED_BY_ID = 7
_IDX_RUNNING_NUMBER = 8


def _convert_and_migrate(connection):
    """Convert rows from old shape (points) to new shape (percentage)."""
    # Read all existing rows with their test running_number.
    rows = connection.execute(
        sa.text(
            """
            SELECT
                tr.id AS result_id,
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

    # Convert points -> percentage using the test's running_number divisor.
    converted_rows = []
    warnings: list[str] = []
    for row in rows:
        result_id = row[_IDX_RESULT_ID]
        test_reg_id = row[_IDX_TEST_REG_ID]
        attended = row[_IDX_ATTENDED]
        points = row[_IDX_SCORE]
        passed = row[_IDX_PASSED]
        notes = row[_IDX_NOTES]
        recorded_at = row[_IDX_RECORDED_AT]
        recorded_by_id = row[_IDX_RECORDED_BY_ID]
        running_number = row[_IDX_RUNNING_NUMBER]

        if points is None:
            # Null stays null — don't invent a value.
            percentage = None
        elif running_number not in SCALE_DIVISORS:
            # Test number outside known range — leave unconverted, warn.
            warnings.append(
                f"test_results.id={result_id}: test running_number={running_number} "
                f"has no known scale; points={points} left unconverted"
            )
            percentage = None  # can't convert reliably
        else:
            divisor = SCALE_DIVISORS[running_number]
            percentage = (points / divisor) * 100.0
            # Surface out-of-range values (don't clamp).
            if percentage < 0 or percentage > 100:
                warnings.append(
                    f"test_results.id={result_id}: points={points} on test #{running_number} "
                    f"converts to {percentage}% — outside 0-100, likely bad source data"
                )

        converted_rows.append((
            result_id,
            test_reg_id,
            attended,
            percentage,
            passed,
            notes,
            recorded_at,
            recorded_by_id,
        ))

    for w in warnings:
        print(f"WARN: {w}")

    # Recreate table with new schema.
    op.execute("ALTER TABLE test_results RENAME TO _test_results_old")
    op.create_table(
        "test_results",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "test_registration_id", sa.Integer,
            sa.ForeignKey("test_registrations.id"),
            unique=True, nullable=False,
        ),
        sa.Column("attended", sa.Boolean, default=False, nullable=False),
        sa.Column("percentage", sa.Float, nullable=True),
        sa.Column("passed", sa.Boolean, nullable=True),
        sa.Column("notes", sa.Text, default="", nullable=False),
        sa.Column(
            "recorded_at", sa.DateTime,
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "recorded_by_id", sa.Integer,
            sa.ForeignKey("users.id"), nullable=False,
        ),
    )

    # Insert converted rows one at a time (works with Alembic op context).
    for row in converted_rows:
        connection.execute(
            sa.text(
                """
                INSERT INTO test_results (id, test_registration_id, attended, percentage,
                                          passed, notes, recorded_at, recorded_by_id)
                VALUES (:r0, :r1, :r2, :r3, :r4, :r5, :r6, :r7)
                """
            ),
            {
                "r0": row[0], "r1": row[1], "r2": row[2], "r3": row[3],
                "r4": row[4], "r5": row[5], "r6": row[6], "r7": row[7],
            },
        )

    op.drop_table("_test_results_old")


def upgrade():
    connection = op.get_bind()

    # Idempotent guard: check if already migrated.
    inspector = sa.inspect(connection)
    columns = {col["name"] for col in inspector.get_columns("test_results")}

    if "percentage" in columns and "points" not in columns:
        # Already migrated — nothing to do.
        return

    if "points" not in columns:
        # No points column (fresh DB, no test_results data) — skip.
        return

    _convert_and_migrate(connection)


def downgrade():
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    columns = {col["name"] for col in inspector.get_columns("test_results")}

    if "points" in columns:
        return  # Already in old shape

    # Read all rows
    rows = connection.execute(
        sa.text(
            """
            SELECT
                tr.id AS result_id,
                tr.test_registration_id,
                tr.attended,
                tr.percentage,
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

    # Convert percentage back to approximate integer points
    restored_rows = []
    for row in rows:
        percentage = row[_IDX_SCORE]
        running_number = row[_IDX_RUNNING_NUMBER]
        divisor = SCALE_DIVISORS.get(running_number, 60)

        if percentage is not None:
            points = round((percentage / 100.0) * divisor)
        else:
            points = None

        restored_rows.append((
            row[_IDX_RESULT_ID],
            row[_IDX_TEST_REG_ID],
            row[_IDX_ATTENDED],
            points,
            row[_IDX_PASSED],
            row[_IDX_NOTES],
            row[_IDX_RECORDED_AT],
            row[_IDX_RECORDED_BY_ID],
        ))

    # Recreate table with old schema
    op.execute("ALTER TABLE test_results RENAME TO _test_results_old")
    op.create_table(
        "test_results",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "test_registration_id", sa.Integer,
            sa.ForeignKey("test_registrations.id"),
            unique=True, nullable=False,
        ),
        sa.Column("attended", sa.Boolean, default=False, nullable=False),
        sa.Column("points", sa.Integer, nullable=True),
        sa.Column("passed", sa.Boolean, nullable=True),
        sa.Column("notes", sa.Text, default="", nullable=False),
        sa.Column(
            "recorded_at", sa.DateTime,
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "recorded_by_id", sa.Integer,
            sa.ForeignKey("users.id"), nullable=False,
        ),
    )

    if restored_rows:
        for row in restored_rows:
            connection.execute(
                sa.text(
                    """
                    INSERT INTO test_results (id, test_registration_id, attended, points,
                                              passed, notes, recorded_at, recorded_by_id)
                    VALUES (:r0, :r1, :r2, :r3, :r4, :r5, :r6, :r7)
                    """
                ),
                {
                    "r0": row[0], "r1": row[1], "r2": row[2], "r3": row[3],
                    "r4": row[4], "r5": row[5], "r6": row[6], "r7": row[7],
                },
            )

    op.drop_table("_test_results_old")
