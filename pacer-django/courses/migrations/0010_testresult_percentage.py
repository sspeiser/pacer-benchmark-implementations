# Migration: Convert test result points to percentage.

# Test 1, 2, 4, 5 use divisor 60
# Test 3, 6 use divisor 30
# Tests outside 1-6 are left unconverted with a warning printed.
# Results that convert to values outside 0-100 are stored as-is (not clamped).

from __future__ import annotations

import sys

from django.db import migrations, models


# Mapping from test running_number to its point scale divisor
SCALE_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """Convert existing points values to percentages based on test number."""
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")

    unknown_scales: list[str] = []
    out_of_range: list[str] = []
    results_to_update: list[TestResult] = []

    for result in TestResult.objects.all():
        if result.points is None:
            continue

        # Look up the test's running_number via registration relationship
        reg = result.test_registration
        test = reg.test
        test_number = test.running_number

        if test_number not in SCALE_DIVISORS:
            unknown_scales.append(
                f"TestResult id={result.id}: test_number={test_number} — no known divisor"
            )
            # Store as-is (unconverted) rather than guessing
            result.percentage = float(result.points)
            results_to_update.append(result)
            continue

        divisor = SCALE_DIVISORS[test_number]
        percentage = result.points / divisor * 100.0
        result.percentage = percentage
        results_to_update.append(result)

        if percentage < 0 or percentage > 100:
            out_of_range.append(
                f"TestResult id={result.id}: "
                f"{result.points}/{divisor} → {percentage}% (out of range)"
            )

    if unknown_scales:
        print("WARNING: Test results with unknown scale (left unconverted):")
        for msg in unknown_scales:
            print(f"  - {msg}", file=sys.stderr)

    if out_of_range:
        print("WARNING: Test results converting to out-of-range percentage (stored as-is):")
        for msg in out_of_range:
            print(f"  - {msg}", file=sys.stderr)

    if results_to_update:
        TestResult.objects.bulk_update(results_to_update, ["percentage"])


def reverse_convert(apps, schema_editor):
    """Reverse migration — restore integer points from percentage.

    This is lossy (precision on fractions is lost).
    """
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")

    results_to_update: list[TestResult] = []

    for result in TestResult.objects.all():
        if result.percentage is None:
            continue
        reg = result.test_registration
        test = reg.test
        test_number = test.running_number

        divisor = SCALE_DIVISORS.get(test_number, 100)
        points = int(round(result.percentage / 100.0 * divisor))
        result.points = points
        results_to_update.append(result)

    if results_to_update:
        TestResult.objects.bulk_update(results_to_update, ["points"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Add the new percentage field initially as nullable
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(null=True, blank=True),
        ),
        # Run data conversion: points → percentage
        migrations.RunPython(convert_points_to_percentage, reverse_convert),
        # Now remove the old points field
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
