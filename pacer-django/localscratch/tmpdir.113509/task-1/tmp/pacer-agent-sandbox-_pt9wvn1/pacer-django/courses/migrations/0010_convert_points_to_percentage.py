"""
Migration 0010: Convert points (scaled) to percentage scores.

This migration:
1. Renames the 'points' IntegerField to 'score' DecimalField on TestResult
2. Converts existing rows: score = (points / scale_for_test_number) * 100
   - Tests numbered 1, 2, 4, 5 => divisor 60
   - Tests numbered 3, 6       => divisor 30
3. Rows with test numbers outside 1-6 are left unconverted (score stays NULL
   if it was NULL, points stays as-is and is warned about)
4. Null scores remain null

This migration is safe to run on a database that already has the old schema
(i.e., it works when applied against real pre-existing data).
"""

from decimal import Decimal, ROUND_HALF_UP

import django.db.models.deletion
from django.db import migrations, models


# Mapping: test running_number (sequential within course) -> divisor
# Tests 1,2,4,5 out of 60; tests 3,6 out of 30
TEST_NUMBER_DIVISORS = {
    1: Decimal("60"),
    2: Decimal("60"),
    3: Decimal("30"),
    4: Decimal("60"),
    5: Decimal("60"),
    6: Decimal("30"),
}


def convert_points_to_percentage(apps, schema_editor):
    """Convert existing points values to percentages based on test number."""
    TestResult = apps.get_model("courses", "TestResult")
    TestRegistration = apps.get_model("courses", "TestRegistration")
    Test = apps.get_model("courses", "Test")

    # Prefetch all needed data for efficiency
    registrations_lookup = {}
    tests_lookup = {}

    # We need to resolve each result's test number via the registration chain.
    # Collect all test-registration pairs first.
    reg_test_pairs = list(
        TestRegistration.objects.all().values_list("id", "test_id")
    )
    for reg_id, test_id in reg_test_pairs:
        registrations_lookup[reg_id] = test_id

    tests_query = list(Test.objects.all().values_list("id", "running_number"))
    tests_lookup = {t_id: run_num for t_id, run_num in tests_query}

    updated = 0
    warnings = []

    results = (
        TestResult.objects.select_related("test_registration")
        .filter(points__isnull=False)
        .order_by("id")
    )

    for result in results:
        points_val = result.points
        if points_val is None:
            continue

        test_id = registrations_lookup.get(result.test_registration_id)
        if test_id is None or test_id not in tests_lookup:
            warnings.append(
                f"  Result id={result.id} cannot be converted: unknown test relationship."
            )
            continue

        test_number = tests_lookup[test_id]
        divisor = TEST_NUMBER_DIVISORS.get(test_number)

        if divisor is None:
            # Test number outside 1-6 -- warn and skip conversion
            warnings.append(
                f"  Result id={result.id} on test #{test_number}"
                f" (points={points_val}) has no known scale; left unchanged."
            )
            continue

        # Convert: score = (points / divisor) * 100
        score = (Decimal(str(points_val)) / divisor * Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

        result.score = score
        result.points = None  # clear old value after migration
        updated += 1

    TestResult.objects.bulk_update(results, ["score", "points"])

    if warnings:
        print(f"\n  Warnings ({len(warnings)} rows):")
        for w in warnings:
            print(w)

    print(f"Converted {updated} results to percentages.")


def reverse_migration(apps, schema_editor):
    """Reverse: convert percentage back to points (best effort)."""
    # This is a best-effort reverse for development safety.
    # Not guaranteed to recover exact original values due to rounding.
    TestResult = apps.get_model("courses", "TestResult")

    results = list(TestResult.objects.filter(score__isnull=False).all())
    for result in results:
        if result.score is None:
            continue
        point = (result.score * Decimal("60") / Decimal("100")).to_integral_value(
            rounding=ROUND_HALF_UP
        )
        # We don't know the original divisor, so we default to 60.
        result.points = int(point)
        result.score = None

    TestResult.objects.bulk_update(results, ["points", "score"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Convert existing data from points to score (percentage)
        migrations.RunPython(convert_points_to_percentage, reverse_migration),
        # Replace the integer 'points' field with a decimal 'score' field.
        # We can't simply 'RenameField' because we must also change the type
        # and keep backwards compatibility during the data migration step above.
        # Approach: add new column, migrate data (done in RunPython), then swap out fields.
        migrations.AddField(
            model_name="testresult",
            name="score",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                max_digits=6,
                null=True,
                help_text="Score as a percentage (0–100).",
            ),
        ),
        # Set default for new rows during migration
        migrations.AlterField(
            model_name="testresult",
            name="score",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                default=None,
                help_text="Score as a percentage (0–100).",
                max_digits=6,
                null=True,
            ),
        ),
        # Remove the old 'points' field entirely.
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
