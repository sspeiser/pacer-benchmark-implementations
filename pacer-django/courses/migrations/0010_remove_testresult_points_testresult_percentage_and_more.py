# Migration: Convert test result points to percentages (0-100)

from decimal import Decimal
import logging

from django.db import migrations, models

logger = logging.getLogger(__name__)

# Divisor mapping: test running_number -> max_points scale
# Tests 1,2,4,5 use divisor 60; tests 3,6 use divisor 30
TEST_SCALES = {
    1: Decimal("60"),
    2: Decimal("60"),
    3: Decimal("30"),
    4: Decimal("60"),
    5: Decimal("60"),
    6: Decimal("30"),
}


def convert_points_to_percentage(apps, schema_editor):
    """
    Data migration: convert existing TestResult.points values to percentage (0-100).

    During this migration's intermediate state:
    - Both 'points' (INT) and 'percentage' (DECIMAL NULL) columns exist in test_results table.
    - We read from 'points', compute conversion, write to 'percentage'.
    - After RemoveField runs, only 'percentage' remains.

    Uses raw SQL via the ORM to avoid issues with Django model state during migration.
    """
    TestResult = apps.get_model("courses", "TestResult")

    # Query test results that have non-null points values
    # select_related ensures we get registration and test data in one query
    qs = (
        TestResult.objects
        .filter(points__isnull=False)
        .select_related("test_registration__test")
    )

    # Get the count first to log
    count = qs.count()
    logger.info(
        "Data migration: found %d TestResult rows with non-null points values",
        count,
    )

    converted = 0
    skipped = 0
    out_of_range = 0

    for tr in qs:
        try:
            reg = tr.test_registration
            if reg is None:
                skipped += 1
                continue

            test = reg.test
            running_number = test.running_number

            # Convert points value to Decimal for calculation
            raw_points = Decimal(str(tr.points))
        except Exception as exc:
            logger.error(
                "TestResult id=%s: failed to access related data - %s",
                tr.id, exc,
            )
            skipped += 1
            continue

        # Check if we know the scale for this test number
        if running_number not in TEST_SCALES:
            logger.warning(
                "TestResult id=%s: test running_number=%s has no known scale - "
                "raw value %s will remain unconverted",
                tr.id, running_number, raw_points,
            )
            skipped += 1
            continue

        # Apply conversion formula: percentage = points / divisor * 100
        divisor = TEST_SCALES[running_number]
        percentage_value = (raw_points / divisor) * Decimal(100)

        # Do NOT clamp - store as-is even if outside 0-100
        # This is a data quality signal that should be visible
        if percentage_value < 0 or percentage_value > 100:
            logger.warning(
                "TestResult id=%s: converted value %s%% is outside 0-100 range "
                "(points=%s, divisor=%s) - storing without clamping",
                tr.id, percentage_value, raw_points, divisor,
            )
            out_of_range += 1

        # Round to decimal_places precision (2) for clean storage
        rounded = percentage_value.quantize(Decimal("0.01"))
        tr.percentage = rounded
        tr.save(update_fields=["percentage"])
        converted += 1

    logger.info(
        "Data migration complete: %d converted, %d skipped, %d out-of-range",
        converted, skipped, out_of_range,
    )


def reverse_convert_percentage_to_points(apps, schema_editor):
    """Reversing this migration would lose precision; not supported."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # 1. Add percentage column (nullable - so existing rows get NULL)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.DecimalField(
                max_digits=6,
                decimal_places=2,
                null=True,
                blank=True,
                help_text="Score as a percentage (0-100)",
            ),
        ),
        # 2. Convert existing points data to percentages
        migrations.RunPython(
            code=convert_points_to_percentage,
            reverse_code=reverse_convert_percentage_to_points,
        ),
        # 3. Remove old points column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
        # (Unrelated schema change) Update material_type choices
        migrations.AlterField(
            model_name="material",
            name="material_type",
            field=models.CharField(
                max_length=20,
                choices=[
                    ("VIDEO", "Video"),
                    ("BOOK", "Book"),
                    ("TEXT", "Text"),
                    ("ARTICLE", "Article"),
                    ("EXERCISE", "Exercise"),
                    ("QUIZ", "Quiz"),
                    ("WORKBOOK", "Workbook"),
                    ("OTHER", "Other"),
                ],
            ),
        ),
    ]
