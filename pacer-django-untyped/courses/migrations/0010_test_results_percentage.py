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


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    results = TestResult.objects.select_related("test_registration__test")
    for result in results.iterator():
        if result.points is None:
            continue

        test_number = result.test_registration.test.running_number
        divisor = SCALES.get(test_number)
        if divisor is None:
            result.percentage = Decimal(result.points)
            print(
                "WARNING: TestResult "
                f"{result.pk} uses unknown test number {test_number}; "
                f"leaving score unconverted at {result.points}."
            )
        else:
            result.percentage = Decimal(result.points) / divisor * Decimal("100")
            if result.percentage < 0 or result.percentage > 100:
                print(
                    "WARNING: TestResult "
                    f"{result.pk} converted to out-of-range percentage "
                    f"{result.percentage} from {result.points} points on test "
                    f"{test_number}."
                )

        result.save(update_fields=["percentage"])


def restore_points(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    results = TestResult.objects.select_related("test_registration__test")
    for result in results.iterator():
        if result.percentage is None:
            continue

        test_number = result.test_registration.test.running_number
        divisor = SCALES.get(test_number)
        if divisor is None:
            result.points = int(result.percentage)
        else:
            result.points = int(result.percentage * divisor / Decimal("100"))
        result.save(update_fields=["points"])


class Migration(migrations.Migration):
    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.DecimalField(
                blank=True,
                decimal_places=4,
                help_text="Score as a percentage from 0 to 100",
                max_digits=16,
                null=True,
                validators=[MinValueValidator(0), MaxValueValidator(100)],
            ),
        ),
        migrations.RunPython(convert_points_to_percentage, restore_points),
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
