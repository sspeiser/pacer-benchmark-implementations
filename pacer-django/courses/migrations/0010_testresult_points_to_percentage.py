from django.db import migrations, models

# Historical score scales per test number (position within the course).
# Tests 1, 2, 4, 5 were graded out of 60; tests 3 and 6 out of 30.
TEST_DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    """One-time conversion of stored points to a 0-100 percentage."""
    TestResult = apps.get_model("courses", "TestResult")
    warnings: list[str] = []

    for result in TestResult.objects.select_related("test_registration__test").iterator(
        chunk_size=500
    ):
        if result.points is None:
            continue
        test_number = result.test_registration.test.running_number
        divisor = TEST_DIVISORS.get(test_number)
        if divisor is None:
            warnings.append(
                f"TestResult id={result.pk} for test number {test_number} has no known scale; left "
                f"unconverted (points={result.points})"
            )
            continue
        percentage = result.points / divisor * 100
        result.points = percentage
        result.save(update_fields=["points"])
        if not 0 <= percentage <= 100:
            warnings.append(
                f"TestResult id={result.pk}: points={result.points} converts to {percentage} for test number {test_number}, "
                "outside 0-100; stored as-is for review"
            )
    for warning in warnings:
        print(f"WARNING: {warning}")


def noop(*args, **kwargs):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
    ]

    operations = [
        migrations.AlterField(
            model_name="testresult",
            name="points",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.RunPython(convert_points_to_percentage, noop),
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="percentage",
        ),
    ]
