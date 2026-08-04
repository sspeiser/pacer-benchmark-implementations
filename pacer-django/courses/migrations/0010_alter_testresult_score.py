from django.db import migrations, models


# Score divisor lookup by test running_number (test number within course)
TEST_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """Convert existing points to percentages based on test number."""
    TestResult = apps.get_model('courses', 'TestResult')
    
    # Get all test results with their associated test's running_number
    for result in TestResult.objects.all().select_related('test_registration__test'):
        points_value = getattr(result, 'points', None)
        if points_value is None:
            continue  # Skip null scores - keep them as-is (score will stay null too)
        
        try:
            test_running_number = result.test_registration.test.running_number
            
            divisor = TEST_DIVISORS.get(test_running_number)
            
            if divisor is None:
                # Test number outside 1-6 range - leave unconverted and warn
                print(f"WARNING: TestResult {result.id} has test running_number={test_running_number}, "
                      f"which has no known divisor. Leaving score unchanged.")
                continue
            
            # Calculate percentage: (points / divisor) * 100
            points_int = int(points_value) if not isinstance(points_value, (int, float)) else points_value
            percentage = round((points_int / divisor) * 100, 2)
            
            # Store the calculated score
            result.score = percentage
            result.save(update_fields=['score'])
            
        except Exception as e:
            print(f"WARNING: TestResult {result.id} conversion error: {e}")


def reverse_noop(apps, schema_editor):
    """No-op reverse - data transformation is lossy."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
    ]

    operations = [
        # Step 1: Add the new score field (nullable to preserve existing data)
        migrations.AddField(
            model_name='testresult',
            name='score',
            field=models.DecimalField(blank=True, decimal_places=2, help_text='Score as percentage (0-100)', max_digits=5, null=True),
        ),
        # Step 2: Convert existing points to percentages using RunPython
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_noop,
        ),
        # Step 3: Remove the old points field
        migrations.RemoveField(
            model_name='testresult',
            name='points',
        ),
    ]
