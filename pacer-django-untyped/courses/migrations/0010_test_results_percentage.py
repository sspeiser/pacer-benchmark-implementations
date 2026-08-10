from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import migrations, models

DIVISORS = {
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

        test_number = result.test_registration.test.running_number
        divisor = DIVISORS.get(test_number)
        if divisor is None:
            print(
                "WARNING: Test result "
                f"{result.pk} has unknown test number {test_number}; "
                f"leaving value {result.percentage} unconverted."
            )
            continue

        percentage = result.percentage / divisor * Decimal("100")
        result.percentage = percentage
        result.save(update_fields=["percentage"])

        if percentage < 0 or percentage > 100:
            print(
                "WARNING: Test result "
                f"{result.pk} converted to out-of-range percentage {percentage} "
                f"for test number {test_number}; review it by hand."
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
                help_text="Score as a percentage from 0 to 100",
                max_digits=12,
                null=True,
                validators=[MinValueValidator(0), MaxValueValidator(100)],
            ),
        ),
        migrations.RunPython(convert_points_to_percentages, migrations.RunPython.noop),
    ]
