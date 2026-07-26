"""Convert test result points to percentage."""

from __future__ import annotations

from typing import Any

from django.db import migrations, models


# Divisor map: test running_number -> max points for that test
DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps: Any, schema_editor: Any) -> None:
    """Convert existing points values to percentages."""
    TestResult = apps.get_model("courses", "TestResult")

    # Fetch all results that have a non-null score
    results = TestResult.objects.filter(
        points__isnull=False,
    ).select_related("test_registration__test")

    converted_count = 0
    skipped_out_of_range_count = 0

    for result in results:
        old_points = result.points
        test_running_number = result.test_registration.test.running_number

        if test_running_number not in DIVISORS:
            # Test number outside known range - skip and warn
            print(
                f"WARNING: TestResult id={result.id} references test "
                f"running_number={test_running_number} (no known divisor). "
                f"Skipping conversion. Raw points value: {old_points}."
            )
            skipped_out_of_range_count += 1
            continue

        divisor = DIVISORS[test_running_number]
        percentage_value = old_points / divisor * 100.0

        # Check if the converted value is outside 0-100
        if percentage_value < 0 or percentage_value > 100:
            print(
                f"WARNING: TestResult id={result.id} converts to "
                f"{percentage_value}% (outside 0-100 range). "
                f"Original points={old_points}, divisor={divisor}. "
                f"Storing unclamped value."
            )

        result.percentage = percentage_value
        result.save(update_fields=["percentage"])
        converted_count += 1

    print(f"Converted {converted_count} test results to percentage format.")
    if skipped_out_of_range_count:
        print(
            f"Skipped {skipped_out_of_range_count} test result(s) with "
            f"unknown test number."
        )


def reverse_convert(apps: Any, schema_editor: Any) -> None:
    """Reverse migration - convert percentage back to points."""
    TestResult = apps.get_model("courses", "TestResult")

    results = TestResult.objects.filter(
        percentage__isnull=False,
    ).select_related("test_registration__test")

    for result in results:
        percentage_value = result.percentage
        test_running_number = result.test_registration.test.running_number

        if test_running_number in DIVISORS:
            divisor = DIVISORS[test_running_number]
            points_value = round(percentage_value / 100.0 * divisor)
            result.points = points_value
            result.save(update_fields=["points"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: Add the new percentage field (nullable, so no DB-level default needed)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        # Step 2: Copy and convert data from points to percentage
        migrations.RunPython(
            code=convert_points_to_percentage,
            reverse_code=reverse_convert,
        ),
        # Step 3: Remove the old points field
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
