from decimal import Decimal

from django.db import migrations, models


def convert_scores(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    warnings = []
    divisors = {1: Decimal("60"), 2: Decimal("60"), 3: Decimal("30"),
                4: Decimal("60"), 5: Decimal("60"), 6: Decimal("30")}

    for result in TestResult.objects.select_related(
        "test_registration__test", "test_registration__user"
    ).iterator():
        if result.percentage is None:
            continue
        number = result.test_registration.test.running_number
        divisor = divisors.get(number)
        if divisor is None:
            warnings.append(
                f"TestResult {result.pk} (user {result.test_registration.user_id}, "
                f"test {number}) has no known test scale; left unconverted"
            )
            continue
        result.percentage = result.percentage * Decimal("100") / divisor
        result.save(update_fields=["percentage"])
        if result.percentage < 0 or result.percentage > 100:
            warnings.append(
                f"TestResult {result.pk} (test {number}) converted to "
                f"{result.percentage}, outside 0-100"
            )

    for warning in warnings:
        print(f"WARNING: {warning}")


def reverse_conversion(apps, schema_editor):
    # This data migration is intentionally not reversible: the old scale is
    # not part of the result and unknown test numbers cannot be reconstructed.
    pass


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
                decimal_places=4,
                help_text="Test score as a percentage from 0 to 100",
                max_digits=24,
                null=True,
            ),
        ),
        migrations.RunPython(convert_scores, reverse_conversion),
    ]
