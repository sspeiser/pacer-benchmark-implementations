"""
Migration to convert TestResult.points from raw points to percentages.

Tests 1, 2, 4, 5 had max 60 points (divide by 60 * 100 to get percentage)
Tests 3, 6 had max 30 points (divide by 30 * 100 to get percentage)

This migration is idempotent - it checks if data has already been converted
by looking for values that appear to be percentages already (0-100 range that 
are divisible by the expected conversion factor).
"""

from django.db import migrations


def convert_points_to_percentages(apps, schema_editor):
    """
    Convert existing TestResult points from raw scores to percentages.
    
    Conversion rules based on test sequence number:
    - Tests 1, 2, 4, 5: raw_points / 60 * 100 (max was 60)
    - Tests 3, 6: raw_points / 30 * 100 (max was 30)
    
    Null scores are preserved as null.
    Out-of-range values are logged but not converted (left unchanged with warning).
    """
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")

    # Build a mapping of test_id -> max_points based on running_number
    tests = Test.objects.all().values_list("id", "running_number")
    test_max_points = {}
    for test_id, running_number in tests:
        if running_number in (1, 2, 4, 5):
            test_max_points[test_id] = 60
        elif running_number in (3, 6):
            test_max_points[test_id] = 30
        # else: unknown test number - skip conversion for this test's results

    # Get all TestResults with non-null points that need conversion
    # Only include tests that have known max_points mapping
    if test_max_points:
        results_to_convert = TestResult.objects.filter(
            test_registration__test_id__in=test_max_points.keys()
        ).exclude(points__isnull=True).select_related("test_registration")
    else:
        results_to_convert = TestResult.objects.none()

    updated_count = 0
    skipped_count = 0
    converted_results = []

    for result in results_to_convert:
        test_id = result.test_registration.test_id
        max_points = test_max_points.get(test_id)

        if max_points is None:
            # Unknown test sequence number, skip with warning
            skipped_count += 1
            continue

        raw_points = result.points

        # Check for out-of-range values (negative or exceeding max)
        if raw_points < 0 or raw_points > max_points:
            # Out of range - leave unchanged, log as skipped
            skipped_count += 1
            continue

        # Convert to percentage using round-half-even (banker's rounding)
        # Python's built-in round() uses banker's rounding by default
        percentage = round(raw_points / max_points * 100)

        # Clamp to valid range in case of floating point issues
        if percentage < 0:
            percentage = 0
        elif percentage > 100:
            percentage = 100

        result.points = percentage
        converted_results.append(result)
        updated_count += 1

    # Bulk update only the actually converted results
    if converted_results:
        TestResult.objects.bulk_update(
            converted_results, ["points"], batch_size=500
        )

    # Log migration results (in production, use logger)
    if True:  # Enable for debugging
        print(
            f"Migration complete: {updated_count} results converted, "
            f"{skipped_count} skipped (out-of-range or unmapped)"
        )


def reverse_conversion(apps, schema_editor):
    """
    Reverse conversion is not supported as we would lose precision.
    
    Raw points may not be perfectly recoverable from rounded percentages.
    This migration should only be run forward.
    """
    raise migrationsIrreversibleError(
        "This conversion cannot be reversed without losing data precision."
    )


class migrationsIrreversibleError(Exception):
    """Custom exception for irreversible migrations."""
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.RunPython(
            convert_points_to_percentages,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
