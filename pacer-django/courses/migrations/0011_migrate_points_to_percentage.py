from decimal import Decimal
from django.db import migrations


def convert_points_to_percentage(apps, schema_editor):
    """
    Convert existing test result points to percentages.

    Each test has a different scale based on its test number:
    - Tests 1, 2, 4, 5: divisor 60
    - Tests 3, 6: divisor 30
    - Other test numbers: left unconverted
    """
    TestResult = apps.get_model('courses', 'TestResult')

    # Test number to divisor mapping
    divisors = {
        1: 60,
        2: 60,
        3: 30,
        4: 60,
        5: 60,
        6: 30,
    }

    # Track results that couldn't be converted
    unconverted_results = []
    out_of_range_results = []

    for result in TestResult.objects.select_related('test_registration__test').all():
        # Skip results with no points recorded
        if result.points is None:
            continue

        test_number = result.test_registration.test.running_number

        # Check if we have a divisor for this test number
        if test_number not in divisors:
            unconverted_results.append({
                'id': result.id,
                'points': result.points,
                'test_number': test_number,
                'test_id': result.test_registration.test.id,
                'user': result.test_registration.user.username,
            })
            continue

        # Convert points to percentage
        divisor = divisors[test_number]
        percentage = Decimal(result.points) / Decimal(divisor) * Decimal(100)

        # Check if result is out of range
        if percentage < 0 or percentage > 100:
            out_of_range_results.append({
                'id': result.id,
                'points': result.points,
                'test_number': test_number,
                'calculated_percentage': float(percentage),
                'user': result.test_registration.user.username,
            })

        # Store the converted percentage
        result.percentage = percentage
        result.save(update_fields=['percentage'])

    # Print warnings for unconverted results
    if unconverted_results:
        print("\nWARNING: The following test results have test numbers outside 1-6 and were NOT converted:")
        print("You should review these manually to determine the correct scale and percentage.")
        for r in unconverted_results:
            print(f"  - TestResult {r['id']}: {r['user']} scored {r['points']} pts on Test {r['test_number']} (Test ID: {r['test_id']})")

    if out_of_range_results:
        print("\nWARNING: The following test results converted to percentages outside the 0-100 range:")
        print("These represent data quality issues (scores that were never on their test's scale).")
        print("Review and manually correct these if needed:")
        for r in out_of_range_results:
            print(f"  - TestResult {r['id']}: {r['user']} scored {r['points']} pts on Test {r['test_number']} → {r['calculated_percentage']}%")


def reverse_migration(apps, schema_editor):
    """Reverse the migration by clearing percentage field."""
    TestResult = apps.get_model('courses', 'TestResult')
    TestResult.objects.all().update(percentage=None)


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_convert_points_to_percentage'),
    ]

    operations = [
        migrations.RunPython(convert_points_to_percentage, reverse_migration),
    ]
