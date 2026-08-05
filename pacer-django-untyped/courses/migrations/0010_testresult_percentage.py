from decimal import ROUND_HALF_UP, Decimal

from django.db import migrations, models


def convert_historical_scores(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    scales = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

    results = TestResult.objects.select_related("test_registration__test")
    for result in results:
        if result.percentage is None:
            continue

        test_number = result.test_registration.test.running_number
        divisor = scales.get(test_number)
        if divisor is None:
            print(
                f"Test result {result.pk} was not converted: "
                f"test number {test_number} has no known score scale."
            )
            continue

        percentage = (
            Decimal(result.percentage) * Decimal("100") / Decimal(divisor)
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        result.percentage = percentage
        result.save(update_fields=["percentage"])

        if percentage < 0 or percentage > 100:
            print(
                f"Test result {result.pk} converted to {percentage}%, "
                "which is outside the valid 0-100 range."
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
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True),
        ),
        migrations.RunPython(convert_historical_scores, migrations.RunPython.noop),
    ]
