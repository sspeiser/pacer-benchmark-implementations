from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import migrations, models


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    scales = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

    for result in TestResult.objects.select_related(
        "test_registration__test", "test_registration__user"
    ).filter(points__isnull=False):
        number = result.test_registration.test.running_number
        divisor = scales.get(number)
        if divisor is None:
            print(
                f"WARNING: TestResult {result.pk} for "
                f"{result.test_registration.user} has unknown test number {number}; "
                "left unconverted."
            )
            continue

        percentage = result.points * Decimal("100") / Decimal(divisor)
        result.points = percentage
        result.save(update_fields=["points"])
        if percentage < 0 or percentage > 100:
            print(
                f"WARNING: TestResult {result.pk} converted to "
                f"{percentage}, outside 0-100; review the data."
            )


class Migration(migrations.Migration):
    dependencies = [("courses", "0009_alter_testdate_registration_deadline")]

    operations = [
        migrations.AlterField(
            model_name="testresult",
            name="points",
            field=models.DecimalField(
                blank=True,
                decimal_places=4,
                max_digits=10,
                null=True,
                validators=[MinValueValidator(0), MaxValueValidator(100)],
            ),
        ),
        migrations.RunPython(convert_points_to_percentage, migrations.RunPython.noop),
        migrations.RenameField(
            model_name="testresult", old_name="points", new_name="percentage"
        ),
        migrations.AlterField(
            model_name="testresult",
            name="percentage",
            field=models.DecimalField(
                blank=True,
                decimal_places=4,
                max_digits=10,
                null=True,
                validators=[MinValueValidator(0), MaxValueValidator(100)],
            ),
        ),
    ]
