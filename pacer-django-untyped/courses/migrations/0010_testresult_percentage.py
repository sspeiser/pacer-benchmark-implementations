from decimal import ROUND_HALF_UP, Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import migrations, models


def convert_points_to_percentages(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    divisors = {
        1: Decimal("60"),
        2: Decimal("60"),
        3: Decimal("30"),
        4: Decimal("60"),
        5: Decimal("60"),
        6: Decimal("30"),
    }

    results = TestResult.objects.exclude(percentage__isnull=True).select_related(
        "test_registration__test"
    )
    for result in results:
        test_number = result.test_registration.test.running_number
        divisor = divisors.get(test_number)
        if divisor is None:
            print(
                f"Test result {result.pk} was not converted: "
                f"test number {test_number} has no known points scale."
            )
            continue

        percentage = (Decimal(result.percentage) * Decimal("100") / divisor).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if percentage < 0 or percentage > 100:
            print(
                f"Test result {result.pk} converted to {percentage}%, outside 0-100; "
                "review the original score."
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
        migrations.RunPython(convert_points_to_percentages, migrations.RunPython.noop),
    ]
