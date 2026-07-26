# Migrate TestResult.points (IntegerField) to percentage (FloatField).
#
# Conversion: points / divisor * 100 where divisor depends on the test's
# running_number (its position within the course):
#   Tests 1, 2, 4, 5 -> divisor 60
#   Tests 3, 6       -> divisor 30

from django.db import migrations, models


SCALE_BY_TEST_NUMBER = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """Convert existing points values to percentages."""
    TestResult = apps.get_model("courses", "TestResult")

    results = TestResult.objects.filter(points__isnull=False)

    warned_unknown_test = False
    warned_out_of_range = False

    for result in results:
        test_number = result.test_registration.test.running_number
        divisor = SCALE_BY_TEST_NUMBER.get(test_number)

        if divisor is None:
            # Test number outside 1-6 — no known scale, leave unconverted
            if not warned_unknown_test:
                warned_unknown_test = True
            print(
                f"WARNING: TestResult id={result.id} references test "
                f"running_number={test_number} — no known scale. "
                f"Left unconverted (points={result.points})."
            )
            continue

        raw_percentage = result.points / divisor * 100

        if raw_percentage < 0 or raw_percentage > 100:
            # Data quality problem — do NOT clamp
            if not warned_out_of_range:
                warned_out_of_range = True
            print(
                f"WARNING: TestResult id={result.id} converts to "
                f"{raw_percentage} (outside 0-100). Stored as-is."
            )

        result.percentage = raw_percentage
        result.save(update_fields=["percentage"])


def reverse_convert(apps, schema_editor):
    """Reverse: convert percentage back to integer points."""
    TestResult = apps.get_model("courses", "TestResult")

    for result in TestResult.objects.filter(percentage__isnull=False):
        test_number = result.test_registration.test.running_number
        divisor = SCALE_BY_TEST_NUMBER.get(test_number)
        if divisor is not None:
            result.points = int(round(result.percentage / 100 * divisor))
            result.save(update_fields=["points"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # 1. Add the new percentage column (nullable so existing rows are fine)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(null=True, blank=True),
        ),
        # 2. Convert data from points -> percentage
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=reverse_convert,
        ),
        # 3. Remove the old points column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
