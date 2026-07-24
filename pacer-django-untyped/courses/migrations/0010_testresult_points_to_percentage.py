from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import migrations, models

# Historically, tests 1, 2, 4, 5 were graded out of 60 points and tests 3, 6
# out of 30. Percentages are unknowable for any other test number.
POINTS_DIVISOR_BY_TEST_NUMBER = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model('courses', 'TestResult')

    results = TestResult.objects.select_related(
        'test_registration__test'
    ).exclude(score_percentage__isnull=True)

    unmapped = []
    for result in results:
        running_number = result.test_registration.test.running_number
        divisor = POINTS_DIVISOR_BY_TEST_NUMBER.get(running_number)
        if divisor is None:
            unmapped.append((result.id, running_number))
            continue
        result.score_percentage = result.score_percentage / divisor * 100
        result.save(update_fields=['score_percentage'])

    if unmapped:
        print(
            "WARNING: could not convert points to percentage for test result(s) "
            "with no known points scale (test number outside 1-6): "
            + ", ".join(
                f"TestResult id={result_id} (test number {number})"
                for result_id, number in unmapped
            )
        )


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
    ]

    operations = [
        migrations.RenameField(
            model_name='testresult',
            old_name='points',
            new_name='score_percentage',
        ),
        migrations.AlterField(
            model_name='testresult',
            name='score_percentage',
            field=models.FloatField(
                blank=True,
                null=True,
                validators=[MinValueValidator(0), MaxValueValidator(100)],
                help_text='Score as a percentage (0-100)',
            ),
        ),
        migrations.RunPython(
            convert_points_to_percentage, migrations.RunPython.noop
        ),
    ]
