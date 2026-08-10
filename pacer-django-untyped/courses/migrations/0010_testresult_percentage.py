from decimal import Decimal

import django.core.validators
from django.db import migrations, models

SCALES = {
    1: Decimal("60"),
    2: Decimal("60"),
    3: Decimal("30"),
    4: Decimal("60"),
    5: Decimal("60"),
    6: Decimal("30"),
}


def convert_points_to_percentages(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    results = TestResult.objects.select_related("test_registration__test").all()

    for result in results.iterator():
        if result.percentage is None:
            continue

        test = result.test_registration.test
        divisor = SCALES.get(test.running_number)
        if divisor is None:
            print(
                "WARNING: Test result "
                f"{result.pk} was not converted: test number "
                f"{test.running_number} has no known points scale."
            )
            continue

        percentage = result.percentage / divisor * Decimal("100")
        result.percentage = percentage
        result.save(update_fields=["percentage"])

        if percentage < 0 or percentage > 100:
            print(
                "WARNING: Test result "
                f"{result.pk} converted to out-of-range percentage {percentage} "
                f"from test number {test.running_number}; review it manually."
            )


def convert_percentages_to_points(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    results = TestResult.objects.select_related("test_registration__test").all()

    for result in results.iterator():
        if result.percentage is None:
            continue

        test = result.test_registration.test
        divisor = SCALES.get(test.running_number)
        if divisor is None:
            continue

        result.percentage = result.percentage / Decimal("100") * divisor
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
                help_text="Score as a percentage from 0 to 100",
                max_digits=12,
                null=True,
                validators=[
                    django.core.validators.MinValueValidator(0),
                    django.core.validators.MaxValueValidator(100),
                ],
            ),
        ),
        migrations.RunPython(
            convert_points_to_percentages,
            convert_percentages_to_points,
        ),
    ]
