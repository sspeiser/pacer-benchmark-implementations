from decimal import Decimal

from django.db import migrations, models
from django.core.validators import MaxValueValidator, MinValueValidator


def convert_historical_scores(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    scales = {1: Decimal("60"), 2: Decimal("60"), 3: Decimal("30"),
              4: Decimal("60"), 5: Decimal("60"), 6: Decimal("30")}

    for result in TestResult.objects.select_related("test_registration__test").all():
        if result.percentage is None:
            continue
        number = result.test_registration.test.running_number
        divisor = scales.get(number)
        if divisor is None:
            print(
                f"WARNING: test result {result.pk} has unknown test number {number}; "
                "score was not converted"
            )
            continue
        converted = Decimal(str(result.percentage)) / divisor * Decimal("100")
        if converted < 0 or converted > 100:
            print(
                f"WARNING: test result {result.pk} converts to {converted}, "
                "outside 0-100; stored without clamping"
            )
        result.percentage = converted
        result.save(update_fields=["percentage"])


def reverse_conversion(apps, schema_editor):
    # This is intentionally only a best-effort reverse for migration tooling.
    TestResult = apps.get_model("courses", "TestResult")
    scales = {1: Decimal("60"), 2: Decimal("60"), 3: Decimal("30"),
              4: Decimal("60"), 5: Decimal("60"), 6: Decimal("30")}
    for result in TestResult.objects.select_related("test_registration__test").all():
        divisor = scales.get(result.test_registration.test.running_number)
        if divisor and result.percentage is not None:
            result.percentage = result.percentage * divisor / Decimal("100")
            result.save(update_fields=["percentage"])


class Migration(migrations.Migration):
    dependencies = [("courses", "0009_alter_testdate_registration_deadline")]

    operations = [
        migrations.RenameField(
            model_name="testresult", old_name="points", new_name="percentage"
        ),
        migrations.AlterField(
            model_name="testresult",
            name="percentage",
            field=models.DecimalField(
                blank=True,
                decimal_places=6,
                max_digits=10,
                null=True,
                validators=[MinValueValidator(0), MaxValueValidator(100)],
            ),
        ),
        migrations.RunPython(convert_historical_scores, reverse_conversion),
    ]
