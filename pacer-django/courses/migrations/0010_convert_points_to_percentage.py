"""
Migration to convert test result points to percentages.

Changes:
- Renames 'points' field to 'percentage' on TestResult model
- Changes field type from IntegerField to DecimalField for fractional percentages
- Converts existing points values to percentages using per-test divisors:
  - Tests 1, 2, 4, 5: divisor = 60
  - Tests 3, 6: divisor = 30
"""

from decimal import Decimal, ROUND_HALF_UP
from django.db import migrations, models
import logging

logger = logging.getLogger(__name__)


# Scale factors by test running_number
# Tests 1, 2, 4, 5 were graded out of 60 points
# Tests 3, 6 were graded out of 30 points
TEST_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """
    Convert existing test result points to percentages.

    For each test result with a non-null score:
    - Look up the divisor based on the test's running_number
    - Convert: percentage = (points / divisor) * 100
    - If no known divisor for the test number, leave unconverted and log warning
    - If converted value is outside 0-100, store it anyway (don't clamp) and log warning
    """
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")

    # Get all tests with their running numbers for quick lookup
    tests = Test.objects.all()
    test_divisors = {t.id: TEST_DIVISORS.get(t.running_number) for t in tests}

    results = TestResult.objects.exclude(points__isnull=True).all()

    converted_count = 0
    unknown_divisor_count = 0
    out_of_range_count = 0
    
    for result in results:
        points = result.points

        if points is None:
            continue

        test_id = result.test_registration.test_id
        divisor = test_divisors.get(test_id)

        if divisor is None:
            # Unknown test number - don't convert, log warning
            logger.warning(
                "TestResult id=%s (test_id=%s): No known divisor for test running_number. "
                "Result left unconverted.",
                result.id,
                test_id,
            )
            unknown_divisor_count += 1
            continue

        # Calculate percentage as Decimal with 2 decimal places
        raw_pct = Decimal(str(points)) / Decimal(str(divisor)) * Decimal("100")
        percentage = raw_pct.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        # Log warning for out-of-range values (don't clamp!)
        if percentage < 0 or percentage > 100:
            logger.warning(
                "TestResult id=%s (test_id=%s): Converted value %s is outside 0-100 range "
                "(points=%s, divisor=%s). Data quality issue - stored as-is.",
                result.id,
                test_id,
                percentage,
                points,
                divisor,
            )
            out_of_range_count += 1

        # Update directly using the ORM (column is now DecimalField)
        TestResult.objects.filter(id=result.id).update(points=percentage)
        converted_count += 1

    logger.info(
        "Migration complete: %d results converted, %d unknown divisor warnings, "
        "%d out-of-range warnings",
        converted_count,
        unknown_divisor_count,
        out_of_range_count,
    )


def reverse_convert_percentage_to_points(apps, schema_editor):
    """
    Reverse migration - converts percentages back to points.

    Note: This is lossy if the percentage had no known divisor.
    We reverse using the same divisors for known test numbers.
    
    During reverse execution, the field is already called 'points' again
    (the Rename was undone first).
    """
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")

    tests = Test.objects.all()
    test_divisors = {t.id: TEST_DIVISORS.get(t.running_number) for t in tests}

    results = TestResult.objects.exclude(points__isnull=True).all().select_related("test_registration")

    for result in results:
        value = result.points  # Called 'points' during reverse after rename was undone

        if value is None:
            continue

        test_id = result.test_registration.test_id
        divisor = test_divisors.get(test_id)
        if divisor is not None:
            # Reverse: points = (percentage / 100) * divisor
            raw_points = Decimal(str(value)) / Decimal("100") * Decimal(str(divisor))
            TestResult.objects.filter(id=result.id).update(points=raw_points)


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: Change column type from INTEGER to NUMERIC before converting data.
        # This ensures precision is preserved during data migration.
        migrations.AlterField(
            model_name="testresult",
            name="points",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text="Test score as a percentage (0-100)",
                max_digits=5,
                null=True,
                verbose_name="percentage",
            ),
        ),
        # Step 2: Run data migration to convert points values to percentages.
        # Column is now DecimalField so precision is preserved.
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_convert_percentage_to_points,
            elidable=True,
        ),
        # Step 3: Rename field from 'points' to 'percentage'.
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="percentage",
        ),
    ]
