# Migration: Convert test result scores from points to percentage (0-100).

from __future__ import annotations

import sys

from django.db import migrations, models


# Divisor lookup: test running_number -> max points for that scale.
# Tests 1,2,4,5 are out of 60; tests 3,6 are out of 30.
POINTS_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """
    Copy converted scores from the old `points` column into the new
    `percentage` column.

    For each result with a non-NULL points value:
    - Look up the divisor for the test's running_number
    - Compute percentage = points / divisor * 100
    - Write into percentage field
    - Null points stay null (not yet graded)
    - Out-of-range test numbers or scores are surfaced, not squelched.
    """
    TestResult = apps.get_model("courses", "TestResult")

    results = TestResult.objects.filter(points__isnull=False).select_related(
        "test_registration__test"
    )

    for result in results:
        test = result.test_registration.test
        running_number = test.running_number
        points = result.points

        if running_number not in POINTS_DIVISORS:
            print(
                f"WARNING: TestResult id={result.id} for test {test.title} "
                f"(running_number={running_number}) has unknown scale. "
                f"Not converting. Current value: {points}",
                file=sys.stderr,
            )
            # Copy raw value so data is at least visible (unconverted)
            result.percentage = float(points) if points is not None else None
            result.save(update_fields=["percentage"])
            continue

        divisor = POINTS_DIVISORS[running_number]
        percentage = (points / divisor) * 100

        if percentage < 0 or percentage > 100:
            print(
                f"WARNING: TestResult id={result.id} for test {test.title} "
                f"(running_number={running_number}) converts to {percentage}% "
                f"— outside 0-100 range. Stored as-is for review.",
                file=sys.stderr,
            )

        result.percentage = percentage
        result.save(update_fields=["percentage"])


def reverse_convert(apps, schema_editor):
    """No-op; reverse conversion is not supported."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # 1. Add the new percentage column (nullable so existing rows are fine)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(
                blank=True,
                null=True,
                help_text="Test score as a percentage (0-100)",
            ),
            preserve_default=False,
        ),
        # 2. Run data migration: copy/convert points → percentage
        migrations.RunPython(convert_points_to_percentage, reverse_code=reverse_convert),
        # 3. Drop the old points column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
