from __future__ import annotations

import decimal

from django.db import migrations, models


# Test number (running_number) → maximum points divisor
TEST_POINT_SCALES = {
    1: decimal.Decimal("60"),
    2: decimal.Decimal("60"),
    3: decimal.Decimal("30"),
    4: decimal.Decimal("60"),
    5: decimal.Decimal("60"),
    6: decimal.Decimal("30"),
}


def convert_points_to_percentage(apps: dict, schema_editor) -> None:
    """
    Convert existing test result points to percentage values.

    For each TestResult with a non-null score value:
    - Look up the test's running_number (position in course)
    - Divide by the scale for that test number and multiply by 100
    - If the test number has no known scale (>6 or <1), skip and warn
    - If conversion yields a value outside 0-100, store it anyway and warn
    """
    TestResult = apps.get_model("courses", "TestResult")

    # Bulk-fetch all results that have a non-null score value, along with
    # their registration and the associated test (for running_number).
    results = list(
        TestResult.objects.filter(points__isnull=False)
        .select_related("test_registration__test")
    )

    to_update: list[TestResult] = []

    for result in results:
        test = result.test_registration.test
        test_number = test.running_number
        original_points = decimal.Decimal(str(result.points))

        if test_number < 1 or test_number not in TEST_POINT_SCALES:
            print(
                f"WARNING: TestResult {result.id} (registration {result.test_registration_id}, "
                f"test running_number={test_number}) has no known scale — left unconverted "
                f"(points={original_points})."
            )
            continue

        divisor = TEST_POINT_SCALES[test_number]
        percentage = original_points / divisor * decimal.Decimal("100")

        if percentage < 0 or percentage > decimal.Decimal("100"):
            print(
                f"WARNING: TestResult {result.id} converts to {percentage}% "
                f"(outside 0-100) — stored unclamped."
            )

        result.points = round(percentage, 2)
        to_update.append(result)

    # Bulk update all converted results
    if to_update:
        TestResult.objects.bulk_update(to_update, ["points"])


def reverse_conversion(apps: dict, schema_editor) -> None:
    """
    Reverse is not meaningfully implementable — the migration is one-way.
    """
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # 1. Change column type from Integer to Decimal so fractional
        #    percentage values can be stored without truncation.
        migrations.AlterField(
            model_name="testresult",
            name="points",
            field=models.DecimalField(
                max_digits=5,
                decimal_places=2,
                null=True,
                blank=True,
                help_text="Score as a percentage (0-100).",
            ),
        ),

        # 2. Convert existing integer points to percentage values.
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_conversion,
        ),

        # 3. Rename the column from "points" to "score".
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="score",
        ),
    ]
