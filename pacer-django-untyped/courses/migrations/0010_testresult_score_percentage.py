# Migration for converting test scores from points to percentage

from django.db import migrations, models
from decimal import Decimal


def migrate_points_to_percentage(apps, schema_editor):
    """
    Migrate existing test result points to percentages.

    Conversion formula: score = (points / divisor) * 100
    where divisor depends on test running_number:
    - Tests 1, 2, 4, 5: divisor = 60
    - Test 3, 6: divisor = 30

    Results with no points stay null.
    Results for tests outside 1-6 are left unconverted and logged as warnings.
    """
    from django.db import connection

    # Get all results that have points recorded (using the old field/column)
    TestResult = apps.get_model('courses', 'TestResult')

    # Get all results with their related test running_number for migration
    results_with_points = TestResult.objects.filter(points__isnull=False).select_related(
        'test_registration__test'
    )

    converted_count = 0
    out_of_range_warnings = []

    for result in results_with_points:
        points_value = int(result.points) if result.points else None

        if points_value is None:
            continue

        registration = result.test_registration
        if registration is None or registration.test is None:
            continue

        test_running_number = registration.test.running_number

        # Define divisors by test number (1-indexed)
        divisor_map = {
            1: Decimal('60'),
            2: Decimal('60'),
            3: Decimal('30'),
            4: Decimal('60'),
            5: Decimal('60'),
            6: Decimal('30'),
        }

        if test_running_number in divisor_map:
            divisor = divisor_map[test_running_number]
            # Convert to percentage: (points / max) * 100
            percentage = (Decimal(str(points_value)) / divisor) * Decimal('100')
            rounded_percentage = round(percentage, 2)

            result.score = rounded_percentage
            result.save()
            converted_count += 1

            # Track scores outside valid range for warning
            if rounded_percentage < 0 or rounded_percentage > 100:
                out_of_range_warnings.append({
                    'id': result.id,
                    'points': points_value,
                    'percentage': float(rounded_percentage),
                    'test_number': test_running_number,
                })
        else:
            # Test number outside known range - log for manual review
            print(f"WARNING: Result ID {result.id} has test running_number {test_running_number} "
                  f"(not in expected range 1-6). Original points value: {points_value}")

    if out_of_range_warnings:
        print(f"\nWARNING: {len(out_of_range_warnings)} test results converted to values outside 0-100%:")
        for item in out_of_range_warnings[:10]:  # Show first 10
            print(f"  Result ID {item['id']}: {item['points']} points -> {item['percentage']}% "
                  f"(test #{item['test_number']})")
        if len(out_of_range_warnings) > 10:
            print(f"  ... and {len(out_of_range_warnings) - 10} more")

    print(f"\nMigrated {converted_count} test results from points to percentage.")


def reverse_migration(apps, schema_editor):
    """Reverse migration - not needed for production but included for completeness."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
    ]

    operations = [
        # Step 1: Add the new score field as DecimalField (before removing points)
        migrations.AddField(
            model_name='testresult',
            name='score',
            field=models.DecimalField(
                max_digits=5, decimal_places=2, null=True, blank=True,
                help_text="Score as percentage (0-100)"
            ),
        ),

        # Step 2: Migrate existing data from points to score with percentage conversion
        migrations.RunPython(
            migrate_points_to_percentage,
            reverse_migration,
        ),

        # Step 3: Remove the old points field after migration
        migrations.RemoveField(
            model_name='testresult',
            name='points',
        ),
    ]