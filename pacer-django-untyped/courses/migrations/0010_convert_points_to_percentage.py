# Generated migration for test score percentage change

from decimal import Decimal
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def migrate_points_to_percentage(apps, schema_editor):
    """
    One-time migration: Convert existing points to percentages.

    For tests 1, 2, 4, 5 (running_number in course's tests ordered by running_number),
    divisor is 60.
    For tests 3 and 6, divisor is 30.

    Test number means the test's position within its course (first test=1, second=2, etc.)
    """
    TestResult = apps.get_model('courses', 'TestResult')
    TestRegistration = apps.get_model('courses', 'TestRegistration')
    Test = apps.get_model('courses', 'Test')

    # Build a mapping of test_id -> divisor based on running_number position in course
    tests = list(Test.objects.select_related('course').order_by('course', 'running_number'))

    test_divisors = {}
    for test in tests:
        running_num = test.running_number

        # Apply conversion rules from spec:
        # Tests 1, 2, 4, 5 -> divisor 60
        # Test 3, 6 -> divisor 30
        if running_num in [1, 2, 4, 5]:
            test_divisors[test.id] = 60
        elif running_num == 3 or running_num == 6:
            test_divisors[test.id] = 30
        else:
            # Test outside 1-6 range - mark as None to indicate no conversion
            test_divisors[test.id] = None

    # Process all test results
    unconverted_results = []

    for result in TestResult.objects.all():
        if result.points is None:
            continue

        # Get the test through the registration relationship
        reg = result.test_registration
        test_id = reg.test_id
        divisor = test_divisors.get(test_id)

        if divisor is None:
            # Test number outside 1-6 - record for warning, skip conversion
            unconverted_results.append(result.id)
            continue

        # Calculate percentage: points / divisor * 100
        points = result.points
        percentage = Decimal(points) / Decimal(divisor) * Decimal(100)

        # Store the converted value (don't clamp - let invalid values through as per spec)
        result.score_percent = round(percentage, 2)
        result.save(update_fields=['score_percent'])

    if unconverted_results:
        print(f"WARNING: {len(unconverted_results)} test results with tests outside range 1-6 were not converted.")


def reverse_migration(apps, schema_editor):
    """Reverse migration - set score_percent back to None."""
    TestResult = apps.get_model('courses', 'TestResult')
    TestResult.objects.update(score_percent=None)


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add the new field first (while keeping old points field for data migration)
        migrations.AddField(
            model_name='testresult',
            name='score_percent',
            field=models.DecimalField(blank=True, decimal_places=2, help_text='Test score as percentage (0-100)', max_digits=5, null=True),
        ),

        # Run data migration to convert points to percentages
        migrations.RunPython(migrate_points_to_percentage, reverse_migration),

        # Remove the old field after data is migrated
        migrations.RemoveField(
            model_name='testresult',
            name='points',
        ),

        # Also update material_type field (this was auto-detected as a change)
        migrations.AlterField(
            model_name='material',
            name='material_type',
            field=models.CharField(choices=[('VIDEO', 'Video'), ('BOOK', 'Book'), ('TEXT', 'Text'), ('ARTICLE', 'Article'), ('EXERCISE', 'Exercise'), ('QUIZ', 'Quiz'), ('WORKBOOK', 'Workbook'), ('OTHER', 'Other')], max_length=20),
        ),
    ]