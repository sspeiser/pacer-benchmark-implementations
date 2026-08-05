from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import migrations, models


def convert_historical_scores(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    results = TestResult.objects.select_related("test_registration__test").filter(
        percentage__isnull=False
    )
    divisors = {
        1: Decimal("60"), 2: Decimal("60"), 3: Decimal("30"),
        4: Decimal("60"), 5: Decimal("60"), 6: Decimal("30"),
    }
    for result in results.iterator():
        number = result.test_registration.test.running_number
        divisor = divisors.get(number)
        if divisor is None:
            print(f"WARNING: TestResult {result.pk} (test number {number}) has no known historical scale; left unconverted.")
            continue
        converted = result.percentage * Decimal("100") / divisor
        if converted < 0 or converted > 100:
            print(f"WARNING: TestResult {result.pk} converts to {converted}, outside 0-100; stored for data-quality review.")
        result.percentage = converted
        result.save(update_fields=["percentage"])


def reverse_conversion(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [("courses", "0009_alter_testdate_registration_deadline")]
    operations = [
        migrations.RenameField(model_name="testresult", old_name="points", new_name="percentage"),
        migrations.AlterField(
            model_name="testresult",
            name="percentage",
            field=models.DecimalField(
                blank=True, decimal_places=4, help_text="Score as a percentage from 0 to 100.",
                max_digits=20, null=True,
                validators=[MinValueValidator(0), MaxValueValidator(100)],
            ),
        ),
        migrations.RunPython(convert_historical_scores, reverse_conversion),
    ]
