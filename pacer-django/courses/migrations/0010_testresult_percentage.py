from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import migrations, models


SCALES = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    results = TestResult.objects.exclude(percentage__isnull=True).select_related(
        "test_registration__test"
    )

    for result in results:
        test_number = result.test_registration.test.running_number
        divisor = SCALES.get(test_number)
        if divisor is None:
            print(
                "Test-result percentage migration: left result "
                f"{result.pk} unconverted because test number {test_number} has no known scale."
            )
            continue

        percentage = (Decimal(result.percentage) * Decimal(100) / Decimal(divisor)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        result.percentage = percentage
        result.save(update_fields=["percentage"])

        if not 0 <= percentage <= 100:
            print(
                "Test-result percentage migration: result "
                f"{result.pk} converted to out-of-range percentage {percentage}."
            )


class Migration(migrations.Migration):
    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="percentage",
        ),
        migrations.AlterField(
            model_name="testresult",
            name="percentage",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                max_digits=24,
                null=True,
                validators=[MinValueValidator(0), MaxValueValidator(100)],
            ),
        ),
        migrations.RunPython(convert_points_to_percentage, migrations.RunPython.noop),
    ]
