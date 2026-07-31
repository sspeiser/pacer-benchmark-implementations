# Rename TestResult.points to score (FloatField) and convert existing data to percentages.


from django.db import migrations, models


TEST_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """
    Convert stored points to percentage values based on test number.

    After RenameField, the column is named 'score' but still holds old integer
    point values. This function converts them in-place.
    """
    TestResult = apps.get_model("courses", "TestResult")

    results_to_update = []
    unconverted_ids = []
    out_of_range = []

    # After RenameField, the column is 'score' (was 'points').
    # All existing values are raw integers from the old scale.
    for result in TestResult.objects.exclude(score__isnull=True):
        test_number = result.test_registration.test.running_number
        if test_number not in TEST_DIVISORS:
            unconverted_ids.append(
                f"TestResult id={result.id} "
                f"(test #{test_number}, user={result.test_registration.user.username})"
            )
            continue

        divisor = TEST_DIVISORS[test_number]
        old_value = result.score  # Holds the old integer points value
        new_value = old_value / divisor * 100
        result.score = new_value

        if new_value < 0 or new_value > 100:
            out_of_range.append(
                f"TestResult id={result.id} "
                f"(test #{test_number}, user={result.test_registration.user.username}): "
                f"{old_value}/{divisor} * 100 = {new_value}"
            )

        results_to_update.append(result)

    if results_to_update:
        TestResult.objects.bulk_update(results_to_update, ["score"])

    if unconverted_ids:
        print(
            "WARNING: The following test results could not be converted "
            "(test number outside 1-6, no known scale):"
        )
        for ref in unconverted_ids:
            print(f"  - {ref}")

    if out_of_range:
        print(
            "WARNING: The following test results converted to values outside 0-100 "
            "(data quality issue, not clamped):"
        )
        for ref in out_of_range:
            print(f"  - {ref}")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: Rename the column from 'points' to 'score' (keeps int type)
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="score",
        ),
        # Step 2: Change column type from Integer to Float
        migrations.AlterField(
            model_name="testresult",
            name="score",
            field=models.FloatField(
                blank=True, help_text="Score as percentage (0-100)", null=True
            ),
        ),
        # Step 3: Data migration — convert old integer values to percentages
        migrations.RunPython(convert_points_to_percentage, migrations.RunPython.noop),
    ]
