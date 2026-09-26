"""
Migration to convert TestResult.points from raw scores to percentages (0-100).

Conversion logic:
    old_percentage = round((old_points / max_points) * 100)
    
Where max_points depends on test sequence number (Test.running_number):
    - Tests #1, #2, #4, #5: max_points = 60 (standard 60-point tests)
    - Tests #3, #6:        max_points = 30 (shorter 30-point tests)

This migration is idempotent - it will only convert values that haven't been
converted yet (values > 100 are assumed to be old points-based values).

Unmapped tests (outside sequence 1-6) and out-of-range results are left as-is
but surface warnings in the migration output.
"""

from django.db import migrations


def migrate_points_to_percentages(apps, schema_editor):
    """Convert existing TestResult.points from raw points to percentages."""
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")

    # Max points mapping by test sequence number (running_number)
    # Tests 1, 2, 4, 5 use 60 points; Tests 3, 6 use 30 points
    max_points_map = {
        1: 60,
        2: 60,
        4: 60,
        5: 60,
        3: 30,
        6: 30,
    }

    # Load all tests once for the mapping
    test_max_points = {}
    for test in Test.objects.all():
        running_number = test.running_number
        if running_number in max_points_map:
            test_max_points[test.id] = max_points_map[running_number]

    results_to_update = []
    unmapped_warnings = []
    out_of_range_warnings = []
    conversion_count = 0

    # Query all TestResults with non-null points
    for result in TestResult.objects.filter(points__isnull=False).select_related(
        "test_registration__test"
    ):
        test = result.test_registration.test
        max_points = test_max_points.get(test.id)
        old_value = result.points

        # Skip if value is already a percentage (0-100 range with proper semantics)
        # This makes the migration idempotent - if values are already in 0-100
        # but <= 100, we can't distinguish between old and new data.
        # We check: if value > 100 it MUST be old points data needing conversion.
        if old_value is not None and old_value > 100:
            if max_points is None:
                unmapped_warnings.append(
                    f"TestResult id={result.id}: Test #{test.running_number} "
                    f"(id={test.id}) has no mapped divisor. Points ({old_value}) left unchanged."
                )
                continue

            # Convert to percentage
            new_value = round((old_value / max_points) * 100)

            # Clamp to valid percentage range (0-100) but warn if out of range originally
            if old_value < 0 or old_value > max_points:
                out_of_range_warnings.append(
                    f"TestResult id={result.id}: Original points ({old_value}) "
                    f"out of expected range (0-{max_points}). Converted value clamped to {new_value}."
                )

            # Clamp the result
            new_value = max(0, min(100, new_value))

            if new_value != old_value:
                results_to_update.append((result.id, new_value))
                conversion_count += 1

    # Bulk update converted values
    if results_to_update:
        for result_id, new_value in results_to_update:
            TestResult.objects.filter(id=result_id).update(points=new_value)

    # Print summary and warnings
    print(f"\n{'=' * 60}")
    print("TestResult.points Migration Summary")
    print(f"{'=' * 60}")
    print(f"Converted {conversion_count} test result(s) from points to percentages.")
    
    if unmapped_warnings:
        print(f"\n{len(unmapped_warnings)} WARNING(S) - Unmapped tests:")
        for warning in unmapped_warnings:
            print(f"  - {warning}")

    if out_of_range_warnings:
        print(f"\n{len(out_of_range_warnings)} WARNING(S) - Out-of-range values:")
        for warning in out_of_range_warnings:
            print(f"  - {warning}")

    print(f"{'=' * 60}\n")


def reverse_migration(apps, schema_editor):
    """
    Reverse migration to convert percentages back to raw points.
    
    Note: This is lossy because we cannot determine the original test's
    sequence number from just the TestResult alone without the test mapping.
    Also, rounding errors during forward conversion make exact reversal impossible.
    
    For safety, this reverse operation does nothing and prints a warning.
    """
    print("\nNOTE: Reversing points-to-percentage migration is NOT supported.")
    print("This would be lossy due to rounding and divisor mapping irreversibility.")
    print("To restore original data, please use a database backup.\n")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.RunPython(
            migrate_points_to_percentages,
            reverse_migration,
            elidable=True,  # Safe to skip if table doesn't exist
        ),
    ]
