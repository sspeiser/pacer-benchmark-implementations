from __future__ import annotations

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


def convert_points_to_percentage(apps, schema_editor) -> None:
    TestResult = apps.get_model("courses", "TestResult")
    results = TestResult.objects.exclude(points__isnull=True).select_related(
        "test_registration__test"
    )

    for result in results.iterator():
        test_number = result.test_registration.test.running_number
        divisor = DIVISORS.get(test_number)
        if divisor is None:
            print(
                "WARNING: TestResult "
                f"{result.pk} has unknown test number {test_number}; "
                "its score was left unconverted."
            )
            continue

        percentage = Decimal(result.points) / divisor * Decimal("100")
        result.points = percentage
        result.save(update_fields=["points"])
        if percentage < 0 or percentage > 100:
            print(
                "WARNING: TestResult "
                f"{result.pk} converted to out-of-range percentage {percentage}."
            )


def convert_percentage_to_points(apps, schema_editor) -> None:
    TestResult = apps.get_model("courses", "TestResult")
    results = TestResult.objects.exclude(points__isnull=True).select_related(
        "test_registration__test"
    )

    for result in results.iterator():
        divisor = DIVISORS.get(result.test_registration.test.running_number)
        if divisor is not None:
            result.points = Decimal(result.points) * divisor / Decimal("100")
            result.save(update_fields=["points"])


class Migration(migrations.Migration):
    dependencies = [("courses", "0009_alter_testdate_registration_deadline")]

    operations = [
        migrations.AlterField(
            model_name="testresult",
            name="points",
            field=models.DecimalField(blank=True, decimal_places=4, max_digits=15, null=True),
        ),
        migrations.RunPython(convert_points_to_percentage, convert_percentage_to_points),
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
                decimal_places=4,
                help_text="Score as a percentage from 0 to 100",
                max_digits=15,
                null=True,
                validators=[MinValueValidator(0), MaxValueValidator(100)],
            ),
        ),
    ]
