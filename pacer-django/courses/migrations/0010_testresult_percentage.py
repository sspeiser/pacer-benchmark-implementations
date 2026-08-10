from __future__ import annotations

from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import migrations, models


SCALES = {
    1: Decimal("60"),
    2: Decimal("60"),
    3: Decimal("30"),
    4: Decimal("60"),
    5: Decimal("60"),
    6: Decimal("30"),
}


def convert_points_to_percentages(apps, schema_editor) -> None:
    TestResult = apps.get_model("courses", "TestResult")
    results = TestResult.objects.select_related("test_registration__test").all()

    for result in results:
        if result.percentage is None:
            continue

        test_number = result.test_registration.test.running_number
        divisor = SCALES.get(test_number)
        if divisor is None:
            print(
                f"WARNING: TestResult {result.pk} has unknown test number "
                f"{test_number}; its score was left unconverted."
            )
            continue

        percentage = Decimal(result.percentage) / divisor * Decimal("100")
        result.percentage = percentage
        result.save(update_fields=["percentage"])
        if percentage < 0 or percentage > 100:
            print(
                f"WARNING: TestResult {result.pk} converted to {percentage}%, "
                "which is outside 0-100; review it by hand."
            )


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
                max_digits=12,
                null=True,
                validators=[MinValueValidator(0), MaxValueValidator(100)],
            ),
        ),
        migrations.RunPython(
            convert_points_to_percentages,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
