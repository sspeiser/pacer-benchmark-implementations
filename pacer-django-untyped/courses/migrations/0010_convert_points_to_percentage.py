# Generated migration for Points -> Percentage conversion

from decimal import Decimal
from django.db import migrations, models


def convert_points_to_percentage(apps, schema_editor):
    """
    Convert existing points to percentages based on test number.

    Test numbers and their divisors:
    - 1, 2, 4, 5: divisor = 60
    - 3, 6: divisor = 30
    - Others: leave unconverted (data quality issue)

    Formula: percentage = (points / divisor) * 100
    """
    TestResult = apps.get_model('courses', 'TestResult')

    warnings = []

    for result in TestResult.objects.select_related(
        'test_registration__test__course'
    ).filter(points__isnull=False):
        test_number = result.test_registration.test.running_number
        points = result.points

        # Map test number to divisor
        if test_number in (1, 2, 4, 5):
            divisor = 60
        elif test_number in (3, 6):
            divisor = 30
        else:
            warnings.append(
                f"Test {test_number}: No known scale, leaving unchanged"
            )
            continue

        # Calculate percentage
        percentage = Decimal(points) / Decimal(divisor) * Decimal(100)

        # Check if percentage is within 0-100
        if percentage < 0 or percentage > 100:
            warnings.append(
                f"Test {test_number}, result id {result.id}: "
                f"Converted to {percentage}% (outside 0-100 range)"
            )

        result.percentage = percentage
        result.save(update_fields=['percentage'])

    if warnings:
        print("\n".join(warnings))


def reverse_conversion(apps, schema_editor):
    """Reverse: clear percentage field."""
    TestResult = apps.get_model('courses', 'TestResult')
    TestResult.objects.all().update(percentage=None)


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
    ]

    operations = [
        migrations.AddField(
            model_name='testresult',
            name='percentage',
            field=models.DecimalField(
                blank=True, decimal_places=2, max_digits=5, null=True,
                help_text='Test score as a percentage (0-100)'
            ),
        ),
        migrations.RunPython(convert_points_to_percentage, reverse_conversion),
        migrations.RemoveField(
            model_name='testresult',
            name='points',
        ),
    ]
