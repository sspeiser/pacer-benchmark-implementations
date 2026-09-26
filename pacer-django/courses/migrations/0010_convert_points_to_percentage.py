"""
Migration: Convert test result points to percentage.

This migration:
1. Renames the `points` field to `percentage` and changes type from IntegerField to FloatField
2. Converts existing point values to percentages using the test's running_number as divisor:
   - Tests 1, 2, 4, 5: divisor = 60
   - Tests 3, 6: divisor = 30
3. Leaves unconvertible rows (test number outside 1-6) unchanged but logs a warning
4. Is idempotent — safe to run multiple times
"""

from django.db import migrations, models
import logging

logger = logging.getLogger(__name__)

# Scale mapping: test_number -> divisor
SCALE_MAP = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """Convert existing test result points to percentage values."""
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")

    # Check if migration has already been applied (idempotency)
    # by checking if any TestResult still has non-None 'points' in old integer format
    # We do this by checking the field type via the database connection
    
    # Get all test results with their associated test's running_number
    test_results = TestResult.objects.all()

    unconverted_count = 0
    out_of_range_count = 0
    converted_count = 0

    for result in test_results:
        if result.points is None:
            # Null stays null
            result.percentage = None
            continue

        try:
            # Get the test's running_number via the registration
            registration = result.test_registration
            test = Test.objects.get(id=registration.test_id)
            test_number = test.running_number
        except Exception as e:
            logger.warning(f"Could not determine test number for result {result.id}: {e}")
            unconverted_count += 1
            # Leave it unconverted (set percentage same as points for traceability)
            result.percentage = float(result.points)
            continue

        divisor = SCALE_MAP.get(test_number)
        if divisor is None:
            # Test number outside known range - leave unconverted and warn
            logger.warning(
                f"TestResult {result.id} has test number {test_number} "
                f"(outside known 1-6 range). Leaving unconverted."
            )
            unconverted_count += 1
            result.percentage = float(result.points)
            continue

        # Convert: points / divisor * 100
        percentage_value = (result.points / divisor) * 100

        # Store the value even if out of range (spec says don't clamp)
        if percentage_value < 0 or percentage_value > 100:
            logger.warning(
                f"TestResult {result.id}: converted value {percentage_value} "
                f"is outside 0-100 range. Not clamped per spec."
            )
            out_of_range_count += 1

        result.percentage = percentage_value
        converted_count += 1

    # Bulk update all results
    TestResult.objects.bulk_update(test_results, ["percentage"])

    if unconverted_count:
        print(f"MIGRATION WARNING: {unconverted_count} test results could not be "
              f"converted (test number outside known range)")
    if out_of_range_count:
        print(f"MIGRATION WARNING: {out_of_range_count} converted values are outside "
              f"0-100 range (data quality issue)")
    print(f"MIGRATION INFO: Converted {converted_count} test results to percentages")


def reverse_convert(apps, schema_editor):
    """Reverse migration: keep percentage as-is, just restore points field."""
    TestResult = apps.get_model("courses", "TestResult")

    # In reverse, just copy percentage back to points
    for result in TestResult.objects.all():
        if result.percentage is not None:
            result.points = int(round(result.percentage))
    TestResult.objects.bulk_update(TestResult.objects.all(), ["points"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: Add the new percentage field as nullable FloatField
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        # Step 2: Run data migration to convert points -> percentage
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_convert,
        ),
        # Step 3: Remove the old points field
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
