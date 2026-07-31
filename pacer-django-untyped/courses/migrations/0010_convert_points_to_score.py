from django.db import migrations, models


def convert_points_to_percentage(apps, schema_editor):
    """
    Convert existing test result points to percentages based on test number.

    Divisor mapping (test running_number -> divisor):
    - Tests 1, 2, 4, 5: out of 60
    - Tests 3, 6: out of 30

    Tests outside 1-6 are left unconverted with a warning.
    Values that convert to outside 0-100 are stored as-is (not clamped).
    """
    TestResult = apps.get_model('courses', 'TestResult')

    divisor_map = {
        1: 60,
        2: 60,
        3: 30,
        4: 60,
        5: 60,
        6: 30,
    }

    results_to_save = []

    for result in TestResult.objects.exclude(points__isnull=True).select_related(
        'test_registration__test'
    ):
        test_number = result.test_registration.test.running_number
        old_points = result.points

        if test_number not in divisor_map:
            print(
                f"  WARNING: TestResult id={result.id}: test #{test_number} has "
                f"no known scale - left unconverted (points={old_points})"
            )
            continue

        divisor = divisor_map[test_number]
        percentage = old_points / divisor * 100.0

        # Store the converted value; don't clamp
        if not (0 <= percentage <= 100):
            print(
                f"  WARNING: TestResult id={result.id}: converted score {percentage} "
                f"is outside 0-100 (points={old_points}, test #{test_number})"
            )

        result.score = percentage
        results_to_save.append(result)

    # Bulk update to minimize queries
    if results_to_save:
        TestResult.objects.bulk_update(results_to_save, ['score'])


def reverse_conversion(apps, schema_editor):
    """
    Reverse: copy score back to points (losing fractional precision).
    This is best-effort; the original integer value may not be recoverable.
    """
    TestResult = apps.get_model('courses', 'TestResult')

    for result in TestResult.objects.exclude(score__isnull=True):
        result.points = int(round(result.score))

    TestResult.objects.bulk_update(
        TestResult.objects.exclude(score__isnull=True), ['points']
    )


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
    ]

    operations = [
        # 1. Add the new score column (nullable so existing rows are valid)
        migrations.AddField(
            model_name='testresult',
            name='score',
            field=models.FloatField(
                blank=True,
                help_text='Score as percentage (0-100)',
                null=True,
            ),
        ),
        # 2. Convert existing data while both columns exist
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=reverse_conversion,
        ),
        # 3. Remove the old points column
        migrations.RemoveField(
            model_name='testresult',
            name='points',
        ),
    ]
