# Generated migration: Convert test results from points to percentage

from decimal import Decimal
from django.db import migrations, models


def convert_points_to_percentage(apps, schema_editor):
    """
    Convert existing test result points to percentages.

    Divisors by test number:
    - Tests 1, 2, 4, 5: divisor 60
    - Tests 3, 6: divisor 30
    - Other test numbers: leave unconverted and warn
    """
    TestResult = apps.get_model('courses', 'TestResult')

    # Mapping of test number to divisor
    divisor_map = {
        1: 60,
        2: 60,
        3: 30,
        4: 60,
        5: 60,
        6: 30,
    }

    # Collect warning messages for out-of-range conversions
    warnings = []
    unconverted = []

    for result in TestResult.objects.select_related('test_registration__test'):
        # Skip if no points value
        if result.points is None:
            continue

        test_number = result.test_registration.test.running_number

        # Check if we have a divisor for this test number
        if test_number not in divisor_map:
            unconverted.append(
                f"TestResult id={result.id} (test #{test_number}): "
                f"points={result.points} - no known divisor"
            )
            continue

        divisor = divisor_map[test_number]
        percentage = Decimal(result.points) / Decimal(divisor) * Decimal(100)

        # Check if result is out of expected range
        if percentage < 0 or percentage > 100:
            warnings.append(
                f"TestResult id={result.id} (test #{test_number}): "
                f"points={result.points} -> {percentage}% (out of 0-100 range)"
            )

        result.percentage = float(percentage)
        result.save(update_fields=['percentage'])

    # Print warnings for manual review
    if warnings:
        print("\n=== Test Results Out of Range ===")
        for warning in warnings:
            print(warning)

    if unconverted:
        print("\n=== Test Results Not Converted (Unknown Test Number) ===")
        for msg in unconverted:
            print(msg)


def reverse_convert(apps, schema_editor):
    """Reverse: restore points from percentage (lossy, not recommended to use)"""
    # We can't reliably reverse this conversion, but we'll set points to None
    # This is just a safety measure; the migration is intended to be one-way
    TestResult = apps.get_model('courses', 'TestResult')

    for result in TestResult.objects.filter(percentage__isnull=False):
        result.points = None
        result.save(update_fields=['points'])


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
    ]

    operations = [
        # Add the new percentage field alongside points
        migrations.AddField(
            model_name='testresult',
            name='percentage',
            field=models.FloatField(
                null=True,
                blank=True,
                help_text='Test score as a percentage (0-100)'
            ),
        ),
        # Run the conversion
        migrations.RunPython(convert_points_to_percentage, reverse_convert),
        # Remove the old points field
        migrations.RemoveField(
            model_name='testresult',
            name='points',
        ),
    ]
