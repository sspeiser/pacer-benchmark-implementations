import django.core.validators
from django.db import migrations, models

# Test results were historically recorded as raw points, graded on a
# per-test scale that lived only in tribal knowledge. This maps each
# test's running_number to the scale its points were graded out of.
POINTS_DIVISOR_BY_TEST_NUMBER = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_score(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    results = TestResult.objects.select_related(
        "test_registration__test"
    ).filter(points__isnull=False)

    warnings = []
    for result in results:
        points = result.points
        test_number = result.test_registration.test.running_number
        divisor = POINTS_DIVISOR_BY_TEST_NUMBER.get(test_number)

        if divisor is None:
            result.score = points
            warnings.append(
                f"TestResult id={result.id}: test number {test_number} has no "
                f"known points scale; left points value {points} unconverted."
            )
        else:
            score = points / divisor * 100
            if not (0 <= score <= 100):
                warnings.append(
                    f"TestResult id={result.id}: converted score {score} for "
                    f"test number {test_number} (points={points}, divisor={divisor}) "
                    "is outside 0-100."
                )
            result.score = score

        result.save(update_fields=["score"])

    for warning in warnings:
        print(f"WARNING: {warning}")


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
    ]

    operations = [
        migrations.AddField(
            model_name='testresult',
            name='score',
            field=models.FloatField(blank=True, help_text='Score as a percentage (0-100).', null=True, validators=[django.core.validators.MinValueValidator(0), django.core.validators.MaxValueValidator(100)]),
        ),
        migrations.RunPython(convert_points_to_score, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name='testresult',
            name='points',
        ),
    ]
