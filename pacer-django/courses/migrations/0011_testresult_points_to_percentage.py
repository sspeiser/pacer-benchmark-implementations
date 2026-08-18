# One-time historical migration: convert legacy unscaled points to percentages.
#
# Every existing test result value is divided by the scale of its test's
# running number (position within the course) and multiplied by 100.
#
# - Ungraded results (null) stay null; no value is invented.
# - Test numbers outside 1-6 have no known scale: the value is left
#   unconverted and a warning is printed for manual review.
# - Values that convert outside 0-100 are a data-quality problem: the formula
#   is applied as written, the result is stored as-is (never clamped), and a
#   warning is printed for manual review.
#
# Runs exactly once (tracked by Django's migration state), so re-running
# `migrate` is safe and never double-converts.

import sys
from decimal import ROUND_HALF_UP, Decimal

from django.db import migrations

# Points scale per test running number (1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30)
SCALE_BY_TEST_NUMBER = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

TWO_DECIMALS = Decimal("0.01")


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    results = TestResult.objects.select_related("test_registration__test").iterator()
    for result in results:
        if result.percentage is None:
            continue

        test_number = result.test_registration.test.running_number
        divisor = SCALE_BY_TEST_NUMBER.get(test_number)
        if divisor is None:
            print(
                f"WARNING: test result {result.pk} (test number {test_number}, "
                f"value {result.percentage}) has no known scale and was left "
                "unconverted for manual review.",
                file=sys.stderr,
            )
            continue

        converted = (result.percentage / divisor * 100).quantize(
            TWO_DECIMALS, rounding=ROUND_HALF_UP
        )
        if not (0 <= converted <= 100):
            print(
                f"WARNING: test result {result.pk} (test number {test_number}, "
                f"value {result.percentage}) converts to {converted}, outside "
                "0-100. Stored as-is for manual review.",
                file=sys.stderr,
            )

        result.percentage = converted
        result.save(update_fields=["percentage"])


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_testresult_percentage'),
    ]

    operations = [
        migrations.RunPython(convert_points_to_percentage, migrations.RunPython.noop),
    ]
