from __future__ import annotations

from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import migrations, models


def convert_historical_scores(apps, schema_editor) -> None:
    TestResult = apps.get_model("courses", "TestResult")
    divisors = {1: Decimal("60"), 2: Decimal("60"), 3: Decimal("30"),
                4: Decimal("60"), 5: Decimal("60"), 6: Decimal("30")}

    for result in TestResult.objects.select_related("test_registration__test").all():
        if result.percentage is None:
            continue
        number = result.test_registration.test.running_number
        divisor = divisors.get(number)
        if divisor is None:
            print(
                f"WARNING: result {result.pk} has unknown test number {number}; "
                "its score was not converted"
            )
            continue
        converted = result.percentage * Decimal("100") / divisor
        if not 0 <= converted <= 100:
            print(
                f"WARNING: result {result.pk} converts to {converted}, outside 0-100; "
                "stored without clamping"
            )
        result.percentage = converted
        result.save(update_fields=["percentage"])


def reverse_conversion(apps, schema_editor) -> None:
    # This migration is intentionally one-way: old points scales are historical
    # knowledge and cannot be recovered for rows with unknown test numbers.
    pass


class Migration(migrations.Migration):
    dependencies = [("courses", "0009_alter_testdate_registration_deadline")]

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
                max_digits=8,
                null=True,
                validators=[MinValueValidator(0), MaxValueValidator(100)],
            ),
        ),
        migrations.RunPython(convert_historical_scores, reverse_conversion),
    ]
