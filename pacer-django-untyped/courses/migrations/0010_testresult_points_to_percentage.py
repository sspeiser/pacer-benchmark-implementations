import django.core.validators
from django.db import migrations, models

# Known scales (max points) for the first six tests of a course.
# Tests 1, 2, 4, 5 were graded out of 60 points; tests 3 and 6 out of 30.
TEST_SCALES = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    """One-time conversion of historical points values to percentages.

    Every existing non-null value is divided by its test's scale and
    multiplied by 100. Results on tests without a known scale (outside 1-6)
    are left unconverted and reported. Results that convert to a value
    outside 0-100 are stored as-is (never clamped) and reported, because
    they indicate the score was never on the scale it claims.
    """
    TestResult = apps.get_model("courses", "TestResult")
    results = TestResult.objects.select_related("test_registration__test").all()

    warnings = []
    for result in results:
        value = result.percentage
        if value is None:
            continue

        test_number = result.test_registration.test.running_number
        divisor = TEST_SCALES.get(test_number)

        if divisor is None:
            warnings.append(
                f"TestResult {result.id}: test {test_number} has no known scale; "
                f"value {value} left unconverted for review."
            )
            continue

        converted = value / divisor * 100
        if converted < 0 or converted > 100:
            warnings.append(
                f"TestResult {result.id}: {value} points on test {test_number} "
                f"converts to {converted}, which is outside 0-100; stored as-is "
                "for review (not clamped)."
            )

        result.percentage = converted
        result.save(update_fields=["percentage"])

    if warnings:
        print("TestResult points -> percentage conversion warnings:")
        for warning in warnings:
            print("  " + warning)


def convert_percentage_to_points(apps, schema_editor):
    """Reverse of convert_points_to_percentage (for rollback)."""
    TestResult = apps.get_model("courses", "TestResult")
    results = TestResult.objects.select_related("test_registration__test").all()

    for result in results:
        value = result.percentage
        if value is None:
            continue

        divisor = TEST_SCALES.get(result.test_registration.test.running_number)
        if divisor is None:
            continue

        result.percentage = value * divisor / 100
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
            field=models.FloatField(
                blank=True,
                help_text="Test score as a percentage (0-100)",
                null=True,
                validators=[
                    django.core.validators.MinValueValidator(0),
                    django.core.validators.MaxValueValidator(100),
                ],
                verbose_name="Score (%)",
            ),
        ),
        migrations.RunPython(
            convert_points_to_percentage,
            convert_percentage_to_points,
        ),
    ]
