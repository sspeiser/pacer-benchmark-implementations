from django.db import migrations, models

# Scale (maximum achievable points) for each test number within a course.
# Tests 1, 2, 4, 5 were graded out of 60; tests 3 and 6 out of 30.
SCALE_BY_TEST_NUMBER = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    """
    Convert historical points values to percentages.

    Each existing result's points value is divided by the scale for its
    test's sequence number and multiplied by 100. Results with no score
    stay null. Results whose test number has no known scale are left
    unconverted, and results that convert to a value outside 0-100 are
    stored as computed -- both are surfaced as printed warnings.
    """
    TestResult = apps.get_model("courses", "TestResult")

    warnings = []
    for result in TestResult.objects.select_related(
        "test_registration__test"
    ).iterator():
        if result.percentage is None:
            continue

        test_number = result.test_registration.test.running_number
        divisor = SCALE_BY_TEST_NUMBER.get(test_number)

        if divisor is None:
            warnings.append(
                f"TestResult id={result.id} (test #{test_number}, value "
                f"{result.percentage}) has no known scale; left unconverted."
            )
            continue

        converted = result.percentage / divisor * 100
        if not (0 <= converted <= 100):
            warnings.append(
                f"TestResult id={result.id} (test #{test_number}, points "
                f"{result.percentage}) converts to {converted}, outside 0-100; "
                f"stored as-is."
            )
        result.percentage = converted
        result.save(update_fields=["percentage"])

    if warnings:
        print("WARNING: TestResult points -> percentage conversion issues:")
        for warning in warnings:
            print(f"  {warning}")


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
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.RunPython(
            convert_points_to_percentage, migrations.RunPython.noop
        ),
    ]
