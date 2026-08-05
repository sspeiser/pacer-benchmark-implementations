from django.db import migrations
from decimal import Decimal


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model('courses', 'TestResult')
    # We need to follow the relationship: TestResult -> TestRegistration -> Test
    results = TestResult.objects.select_related('test_registration__test').all()

    for result in results:
        if result.points is None:
            continue

        test_num = result.test_registration.test.running_number
        points = Decimal(result.points)

        if test_num in [1, 2, 4, 5]:
            divisor = Decimal('60')
            percentage = (points / divisor) * 100
        elif test_num in [3, 6]:
            divisor = Decimal('30')
            percentage = (points / divisor) * 100
        else:
            print(f"Warning: No known scale for Test {test_num}, result ID {result.id}. Leaving unconverted.")
            percentage = points

        if percentage < 0 or percentage > 100:
            print(f"Warning: Result ID {result.id} converts to value outside 0-100: {percentage}")

        result.percentage = percentage
        result.save()


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_testresult_percentage_alter_material_material_type'),
    ]

    operations = [
        migrations.RunPython(convert_points_to_percentage),
    ]
