from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import migrations, models


SCALES = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_historical_scores(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    for result in TestResult.objects.select_related("test_registration__test").exclude(
        percentage__isnull=True
    ):
        test_number = result.test_registration.test.running_number
        divisor = SCALES.get(test_number)
        if divisor is None:
            print(
                f"TestResult {result.pk} was not converted: test number "
                f"{test_number} has no known score scale."
            )
            continue

        percentage = (
            Decimal(result.percentage) * Decimal("100") / Decimal(divisor)
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if not Decimal("0") <= percentage <= Decimal("100"):
            print(
                f"TestResult {result.pk} converted to out-of-range percentage "
                f"{percentage}; review this historical score."
            )
        result.percentage = percentage
        result.save(update_fields=["percentage"])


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
                max_digits=10,
                null=True,
                validators=[MinValueValidator(0), MaxValueValidator(100)],
            ),
        ),
        migrations.RunPython(convert_historical_scores, migrations.RunPython.noop),
    ]
