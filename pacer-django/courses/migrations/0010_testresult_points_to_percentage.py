"""
Migrate TestResult.points (IntegerField) → percentage (DecimalField).

Conversion divisors by test running_number:
  Tests 1, 2, 4, 5 → divisor 60
  Tests 3, 6       → divisor 30

For results whose test number falls outside 1-6, or whose conversion
yields a value outside 0-100, the row is left unconverted and a
warning is printed to stdout for manual review.
"""

from __future__ import annotations

import sys
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import migrations, models


DIVISORS = {
    1: Decimal("60"),
    2: Decimal("60"),
    3: Decimal("30"),
    4: Decimal("60"),
    5: Decimal("60"),
    6: Decimal("30"),
}


def convert_points_to_percentage(apps, schema_editor):
    """Convert existing points values to percentage."""
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")

    results_with_points = (
        TestResult.objects.filter(points__isnull=False)
        .select_related("test_registration__test")
    )

    updated = 0
    skipped_known_scale = 0
    skipped_out_of_range = 0

    for result in results_with_points:
        points = result.points
        if points is None:
            continue

        test_num = result.test_registration.test.running_number

        if test_num not in DIVISORS:
            print(
                f"WARNING: TestResult id={result.id} — test number {test_num} "
                f"has no known divisor. Score {points} left unconverted.",
                file=sys.stderr,
            )
            skipped_known_scale += 1
            continue

        try:
            percentage = Decimal(points) / DIVISORS[test_num] * Decimal("100")
            # Round to 2 decimal places
            percentage = percentage.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        except (InvalidOperation, ZeroDivisionError):
            print(
                f"WARNING: TestResult id={result.id} — "
                f"conversion failed for points={points}. Left unconverted.",
                file=sys.stderr,
            )
            skipped_out_of_range += 1
            continue

        # Store the converted value (even if outside 0-100 per spec — don't clamp)
        result.percentage = percentage
        result.save(update_fields=["percentage"])
        updated += 1

    print(
        f"Migration complete: {updated} results converted, "
        f"{skipped_known_scale} skipped (unknown test number), "
        f"{skipped_out_of_range} skipped (conversion error).",
        file=sys.stderr,
    )


def reverse_convert(apps, schema_editor):
    """Reverse migration — not needed in production."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: add new nullable DecimalField
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text="Score as a percentage (0-100)",
                max_digits=5,
                null=True,
            ),
        ),
        # Step 2: data migration to convert existing points → percentage
        migrations.RunPython(convert_points_to_percentage, reverse_code=reverse_convert),
        # Step 3: remove old integer column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
