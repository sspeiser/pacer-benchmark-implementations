# Migration: Convert test result points to percentage (0-100)

from __future__ import annotations

from django.db import migrations, models


# Known scales per test running_number (1-indexed position in course)
SCALE_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """
    Convert existing TestResult.points to percentage values.

    - Tests 1,2,4,5 use divisor 60; tests 3,6 use divisor 30.
    - Null scores stay null.
    - Results whose test number is outside 1-6 are left unconverted with a warning.
    - Results that convert to a value outside 0-100 are stored as-is with a warning.
    """
    TestResult = apps.get_model("courses", "TestResult")

    # Bulk fetch all results that have a non-null points value
    rows = list(
        TestResult.objects.filter(points__isnull=False)
        .select_related("test_registration__test")
        .values_list("id", "test_registration__test__running_number", "points")
    )

    if not rows:
        return

    updated = []
    warnings = []

    for row_id, running_number, points in rows:
        divisor = SCALE_DIVISORS.get(running_number)
        if divisor is None:
            warnings.append(
                f"TestResult id={row_id}: test running_number={running_number} has "
                f"no known scale (points={points}). Skipping conversion."
            )
            continue

        percentage = (points / divisor) * 100.0

        if percentage < 0 or percentage > 100:
            warnings.append(
                f"TestResult id={row_id}: points={points} on test #{running_number} "
                f"converts to {percentage}% (outside 0-100). Stored as-is."
            )

        updated.append(TestResult(id=row_id, percentage=percentage))

    # Bulk update converted rows
    if updated:
        TestResult.objects.bulk_update(updated, ["percentage"])

    for warning in warnings:
        print(warning)


def reverse_convert(apps, schema_editor):
    """
    Reverse: set points from percentage using the same divisor logic.
    This is approximate (rounds to nearest int), so the reverse migration
    may not reproduce original data perfectly for fractional percentages.
    """
    TestResult = apps.get_model("courses", "TestResult")

    rows = list(
        TestResult.objects.filter(percentage__isnull=False)
        .select_related("test_registration__test")
        .values_list("id", "test_registration__test__running_number", "percentage")
    )

    if not rows:
        return

    updated = []
    for row_id, running_number, percentage in rows:
        divisor = SCALE_DIVISORS.get(running_number)
        if divisor is None:
            # Can't reverse without knowing the scale; leave as 0
            continue
        # Reverse: points = percentage / 100 * divisor
        points = round(percentage / 100.0 * divisor)
        updated.append(TestResult(id=row_id, points=points))

    if updated:
        TestResult.objects.bulk_update(updated, ["points"])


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
                help_text="Score as a percentage (0-100)",
                null=True,
            ),
        ),
        # 2. Convert existing points values to percentages
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_convert,
        ),
        # 3. Remove the old points column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
