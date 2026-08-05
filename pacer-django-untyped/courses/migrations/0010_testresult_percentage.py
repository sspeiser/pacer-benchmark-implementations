from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import migrations, models


SCALES = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_historical_points(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    for result in TestResult.objects.select_related("test_registration__test"):
        if result.percentage is None:
            continue

        test_number = result.test_registration.test.running_number
        divisor = SCALES.get(test_number)
        if divisor is None:
            print(
                f"Test result {result.pk} was not converted: "
                f"test number {test_number} has no known points scale."
            )
            continue

        percentage = Decimal(result.percentage) * Decimal("100") / Decimal(divisor)
        result.percentage = percentage
        result.save(update_fields=["percentage"])

        if not Decimal("0") <= percentage <= Decimal("100"):
            print(
                f"Test result {result.pk} converted to {percentage}%, "
                "which is outside the valid percentage range."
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
                max_digits=12,
                null=True,
                validators=[
                    MinValueValidator(Decimal("0")),
                    MaxValueValidator(Decimal("100")),
                ],
            ),
        ),
        migrations.RunPython(convert_historical_points, migrations.RunPython.noop),
    ]
