"""
Migration: Convert test result scores from raw points to percentage (0-100).

The existing `points` field is replaced by a `percentage` FloatField.
Historical data is converted using per-test divisors:
  Tests 1, 2, 4, 5 → divisor 60
  Tests 3, 6         → divisor 30

Null scores remain null. Test numbers outside 1-6 are left unconverted
(with a printed warning). Out-of-range converted values are not clamped;
they are stored as-is and surfaced for manual review.
"""

from __future__ import annotations

from django.db import migrations, models
import django.db.models


# Mapping: test running_number → points divisor
POINTS_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def migrate_points_to_percentage(apps, schema_editor):
    """
    Convert existing TestResult points values to percentage.

    - Looks up each result's test running_number via test_registration → test
    - Applies the appropriate divisor from POINTS_DIVISORS
    - Null scores are left as null (no invention)
    - Unmapped test numbers or out-of-range results are surfaced and stored as-is
    """
    TestResult = apps.get_model("courses", "TestResult")

    # Prefetch all relevant data in bulk to avoid N+1 queries
    results_with_points = list(
        TestResult.objects.filter(points__isnull=False)
        .select_related("test_registration", "test_registration__test")
    )

    for result in results_with_points:
        points = result.points
        test_reg = result.test_registration
        test = getattr(test_reg, "test", None)

        if test is None:
            # Orphaned registration; cannot determine divisor
            print(
                f"WARNING: TestResult id={result.id} has no associated test. "
                f"Point value {points} left as percentage (unconverted)."
            )
            continue

        running_number = test.running_number
        if running_number not in POINTS_DIVISORS:
            divisor_str = f"test #{running_number}"
            print(
                f"WARNING: TestResult id={result.id} belongs to "
                f"{divisor_str}, which has no known divisor. "
                f"Point value {points} left as percentage (unconverted)."
            )
            continue

        divisor = POINTS_DIVISORS[running_number]
        percentage = points / divisor * 100

        result.percentage = percentage

        # Surface out-of-range values for review
        if percentage < 0 or percentage > 100:
            print(
                f"WARNING: TestResult id={result.id} converted to {percentage}% "
                f"(outside 0-100). Score was {points}/ {divisor}. Stored as-is."
            )

    # Bulk update all converted results at once
    TestResult.objects.bulk_update(
        [r for r in results_with_points if r.percentage is not None],
        ["percentage"],
    )


def reverse_migration(apps, schema_editor):
    """
    Reverse conversion: percentage back to points.

    This attempts to reverse the conversion using the same divisors.
    It may lose precision due to rounding in the forward direction.
    """
    TestResult = apps.get_model("courses", "TestResult")

    results_with_percentage = list(
        TestResult.objects.filter(percentage__isnull=False)
        .select_related("test_registration", "test_registration__test")
    )

    for result in results_with_percentage:
        percentage = result.percentage
        test_reg = result.test_registration
        test = getattr(test_reg, "test", None)

        if test is None or test.running_number not in POINTS_DIVISORS:
            continue

        divisor = POINTS_DIVISORS[test.running_number]
        # Reverse: percentage * divisor / 100 → points (rounded to int)
        result.points = round(percentage * divisor / 100)

    TestResult.objects.bulk_update(
        [r for r in results_with_percentage if r.points is not None],
        ["points"],
    )


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: Add the new percentage column (nullable, so no data requirement)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(
                blank=True, null=True, help_text="Score as a percentage (0-100)"
            ),
        ),
        # Step 2: Convert existing data from points → percentage
        migrations.RunPython(
            migrate_points_to_percentage,
            reverse_migration,
            elidable=True,
        ),
        # Step 3: Remove the old points column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
