"""
Convert historical test result points to percentages.

One-time conversion of the unscaled points recorded before results were
stored as 0-100 percentages. The scale was per-test and only known
out-of-band: tests 1, 2, 4 and 5 were graded out of 60 points, tests 3
and 6 out of 30.

- Null scores stay null; nothing is invented.
- A result whose test number is outside 1-6 has no known scale and is
  left unconverted, with a printed warning naming it for review.
- A result that converts outside 0-100 is stored as computed (not
  clamped) and surfaced with a warning, so the bad data stays visible.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.db import migrations, models

# Test number (position within the course) -> points scale it was graded on.
TEST_DIVISORS: dict[int, int] = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps: Any, schema_editor: Any) -> None:
    test_result = apps.get_model("courses", "TestResult")

    results = test_result.objects.select_related("test_registration__test")
    unconverted: list[Any] = []
    out_of_range: list[tuple[Any, float]] = []

    for result in results:
        if result.points is None:
            continue

        test_number = result.test_registration.test.running_number
        divisor = TEST_DIVISORS.get(test_number)
        if divisor is None:
            unconverted.append(result)
            continue

        percentage = float(
            (Decimal(result.points) / Decimal(divisor) * Decimal(100)).quantize(
                Decimal("0.01")
            )
        )
        if not 0.0 <= percentage <= 100.0:
            out_of_range.append((result, percentage))

        result.percentage = percentage
        result.save(update_fields=["percentage"])

    for result in unconverted:
        test = result.test_registration.test
        print(
            f"WARNING: test result {result.pk} (test {test.running_number} "
            f"'{test.title}', points={result.points}) left unconverted: "
            f"no known scale for this test number"
        )

    for result, percentage in out_of_range:
        test = result.test_registration.test
        print(
            f"WARNING: test result {result.pk} (test {test.running_number} "
            f"'{test.title}') converted to {percentage}%, which is outside "
            f"0-100: the score was never on the scale it claims"
        )


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.RunPython(
            convert_points_to_percentage, migrations.RunPython.noop
        ),
        migrations.RemoveField(model_name="testresult", name="points"),
    ]
