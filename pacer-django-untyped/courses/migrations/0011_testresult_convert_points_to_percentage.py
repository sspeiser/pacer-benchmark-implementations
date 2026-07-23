# Generated manually
from django.db import migrations


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model('courses', 'TestResult')

    divisor_map = {
        1: 60,
        2: 60,
        3: 30,
        4: 60,
        5: 60,
        6: 30,
    }

    out_of_range_results = []
    unconverted_results = []
    out_of_range_conversions = []

    for result in TestResult.objects.select_related('test_registration__test'):
        if result.points is None:
            continue

        test_number = result.test_registration.test.running_number

        if test_number not in divisor_map:
            unconverted_results.append(
                f"ID {result.id}: Test #{test_number} (no known scale)"
            )
            continue

        divisor = divisor_map[test_number]
        percentage = (result.points / divisor) * 100

        if percentage < 0 or percentage > 100:
            out_of_range_conversions.append(
                f"ID {result.id}: Test #{test_number} converted {result.points} pts to {percentage}% (outside 0-100)"
            )

        result.percentage = percentage
        result.save(update_fields=['percentage'])

    if unconverted_results:
        print("\nWARNING: Test results with unmapped test numbers (no divisor, left unconverted):")
        for msg in unconverted_results:
            print(f"  {msg}")

    if out_of_range_conversions:
        print("\nWARNING: Test results that converted outside the 0-100 range (data quality issue):")
        for msg in out_of_range_conversions:
            print(f"  {msg}")


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_testresult_add_percentage'),
    ]

    operations = [
        migrations.RunPython(convert_points_to_percentage, noop),
    ]
