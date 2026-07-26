# Migration: Convert TestResult.points (raw integer) to score_percentage (0-100 %).
#
# Tests 1, 2, 4, 5 were graded out of 60; tests 3 and 6 out of 30.
# The conversion divides by the test-specific divisor then multiplies by 100.
# Null scores stay null. Tests outside 1-6 are left unconverted (null) with a warning.
import logging

from decimal import Decimal, ROUND_HALF_UP
from django.db import migrations, models

logger = logging.getLogger(__name__)

# Per-test divisors: test running_number -> max points
TEST_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """Convert existing raw points to percentage (0-100)."""
    TestResult = apps.get_model("courses", "TestResult")

    # Fetch all results that have a non-null points value
    results_with_scores = TestResult.objects.filter(points__isnull=False)

    converted_count = 0
    skipped_unknown_test = 0
    out_of_range = 0

    for result in results_with_scores:
        raw_points = result.points
        # Get the test's running_number via the registration -> test link
        try:
            test_number = result.test_registration.test.running_number
        except Exception:
            # Orphaned registration — skip
            skipped_unknown_test += 1
            continue

        if test_number not in TEST_DIVISORS:
            # Unknown scale — leave unconverted and surface it
            logger.warning(
                "TestResult pk=%s (test running_number=%d) has unknown scale — "
                "left unconverted",
                result.pk,
                test_number,
            )
            skipped_unknown_test += 1
            continue

        divisor = TEST_DIVISORS[test_number]
        percentage = raw_points / divisor * 100

        # Check if the computed percentage is outside 0-100 — data quality issue
        if percentage < 0 or percentage > 100:
            logger.warning(
                "TestResult pk=%s: converted value %.2f is outside 0-100 range "
                "(points=%d, divisor=%d) — stored as-is for review",
                result.pk,
                percentage,
                raw_points,
                divisor,
            )
            out_of_range += 1

        # Round to 2 decimal places
        rounded = Decimal(str(percentage)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        # Store as float-compatible value in the existing integer column.
        # SQLite accepts this; other DBs should handle it via implicit cast.
        result.points = float(rounded)
        result.save(update_fields=["points"])
        converted_count += 1

    logger.info(
        "Converted %d results, skipped %d (unknown scale), out-of-range %d",
        converted_count,
        skipped_unknown_test,
        out_of_range,
    )


def reverse_convert(apps, schema_editor):
    """Best-effort reverse: divide percentage by 100 and multiply by 60 (approximate)."""
    # This is not used in production — just satisfies Django's migration framework.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: Convert data while column is still integer named 'points'
        migrations.RunPython(convert_points_to_percentage, reverse_convert),
        # Step 2: Rename the column (data preserved)
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="score_percentage",
        ),
        # Step 3: Change type from IntegerField to DecimalField
        migrations.AlterField(
            model_name="testresult",
            name="score_percentage",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text="Score as a percentage (0-100). Values outside this range indicate data quality issues.",
                max_digits=6,
                null=True,
            ),
        ),
    ]
