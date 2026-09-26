"""
Migration to convert test result points to percentages.

Test scores were recorded as raw "points" with no stored notion of scale.
The actual scale was tribal knowledge:
- Tests 1, 2, 4, 5: out of 60 points
- Tests 3, 6: out of 30 points

This migration:
1. Converts existing points to percentages (0-100)
2. Changes the field from IntegerField (points) to FloatField (percentage_score)
3. Is idempotent — safe to run multiple times
"""

from __future__ import annotations

from django.db import migrations, models

# Test running_number -> divisor mapping
SCALES = {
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

    For each TestResult with a non-null points value:
    - Look up the test's running_number
    - Convert points to percentage using the appropriate divisor
    - Store the percentage in the new field
    - Print warnings for unmappable or out-of-range values
    """
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")

    # Collect all test IDs and their running_numbers
    tests = Test.objects.all().prefetch_related("registrations__result")
    test_number_map: dict[int, int] = {
        t.id: t.running_number for t in tests
    }

    results_to_update = []
    warnings: list[str] = []

    for result in TestResult.objects.filter(points__isnull=False).select_related(
        "test_registration__test"
    ):
        test_id = result.test_registration.test_id
        test_running_number = test_number_map.get(test_id)

        if test_running_number is None:
            # No test found for this registration (shouldn't happen normally)
            warnings.append(
                f"TestResult {result.id}: no test found for registration "
                f"{result.test_registration_id}, leaving unconverted"
            )
            continue

        if test_running_number not in SCALES:
            # Test number outside known range 1-6
            warnings.append(
                f"TestResult {result.id}: test #{test_running_number} has no "
                f"known scale, leaving unconverted (points={result.points})"
            )
            continue

        divisor = SCALES[test_running_number]
        old_points = result.points

        # Apply the conversion formula
        percentage = (old_points / divisor) * 100.0

        # Warn about values that don't fit the expected range
        if percentage < 0 or percentage > 100:
            warnings.append(
                f"TestResult {result.id}: converted value {percentage} is "
                f"outside 0-100 range (was {old_points}/{divisor}), stored as-is"
            )

        results_to_update.append(
            TestResult(
                id=result.id,
                percentage_score=percentage,
            )
        )

    for w in warnings:
        print(f"  WARNING: {w}")

    # Bulk update with new percentage values and clear old points
    for result in results_to_update:
        TestResult.objects.filter(id=result.id).update(
            percentage_score=result.percentage_score,
            points=None,  # Clear old field
        )


def reverse_convert(apps, schema_editor):
    """
    Reverse migration: convert percentage back to a placeholder points value.

    Note: This lossy — we don't know the original scale without the test number,
    so we just store the percentage as integer (which may not match original).
    """
    TestResult = apps.get_model("courses", "TestResult")

    # Simply copy percentage to points as a rough approximation
    # This is lossy but better than nothing for reversal
    TestResult.objects.filter(percentage_score__isnull=False, points__isnull=True).update(
        points=models.F("percentage_score")
    )


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: Add the new percentage_score field initially allowing null
        migrations.AddField(
            model_name="testresult",
            name="percentage_score",
            field=models.FloatField(
                blank=True,
                help_text="Score as a percentage (0-100)",
                null=True,
            ),
        ),
        # Step 2: Run data migration to convert existing points to percentages
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=reverse_convert,
        ),
        # Step 3: Remove the old points field
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
