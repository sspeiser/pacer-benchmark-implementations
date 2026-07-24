from decimal import ROUND_HALF_UP, Decimal

from django.db import migrations, models

TWO_PLACES = Decimal("0.01")

# Historical per-test point scales; test numbers outside this map have no
# known scale and are left unconverted for manual review.
DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    results = TestResult.objects.select_related(
        "test_registration__test"
    ).filter(points__isnull=False)

    for result in results:
        running_number = result.test_registration.test.running_number
        divisor = DIVISORS.get(running_number)
        if divisor is None:
            print(
                f"WARNING: TestResult id={result.id} belongs to test "
                f"running_number={running_number}, which has no known point "
                f"scale. Left unconverted (points={result.points})."
            )
            continue

        percentage = ((Decimal(result.points) / Decimal(divisor)) * 100).quantize(
            TWO_PLACES, rounding=ROUND_HALF_UP
        )
        if percentage < 0 or percentage > 100:
            print(
                f"WARNING: TestResult id={result.id} converts to "
                f"{percentage}%, which is outside 0-100. Stored as-is for "
                f"review (points={result.points}, divisor={divisor})."
            )

        result.percentage = percentage
        result.save(update_fields=["percentage"])


def noop(apps, schema_editor):
    pass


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
                decimal_places=2,
                help_text="Score as a percentage (0-100)",
                max_digits=7,
                null=True,
            ),
        ),
        migrations.RunPython(convert_points_to_percentage, noop),
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
