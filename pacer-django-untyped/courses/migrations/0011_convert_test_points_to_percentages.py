# Data migration to convert test result points to percentages

from django.db import migrations


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model('courses', 'TestResult')

    divisors = {
        1: 60,
        2: 60,
        3: 30,
        4: 60,
        5: 60,
        6: 30,
    }

    flagged_results = []

    for result in TestResult.objects.select_related('test_registration__test').all():
        if result.points is None:
            continue

        test_number = result.test_registration.test.running_number

        if test_number not in divisors:
            flagged_results.append({
                'id': result.id,
                'test_id': result.test_registration.test.id,
                'test_number': test_number,
                'points': result.points,
                'reason': f'Test number {test_number} is outside the known scale 1-6'
            })
            continue

        divisor = divisors[test_number]
        percentage = float(result.points) / divisor * 100

        if percentage < 0 or percentage > 100:
            flagged_results.append({
                'id': result.id,
                'test_id': result.test_registration.test.id,
                'test_number': test_number,
                'points': result.points,
                'percentage': percentage,
                'reason': f'Converted percentage {percentage:.2f}% is outside 0-100 range'
            })

        result.points = percentage
        result.save()

    if flagged_results:
        print("\n=== FLAGGED TEST RESULTS ===")
        print("The following test results had issues during migration and may need manual review:")
        for flag in flagged_results:
            if 'percentage' in flag:
                print(f"  Result ID {flag['id']}: {flag['points']} points on test {flag['test_number']} converted to {flag['percentage']:.2f}% - {flag['reason']}")
            else:
                print(f"  Result ID {flag['id']}: {flag['points']} points on test {flag['test_number']} - {flag['reason']}")
        print("=" * 50 + "\n")


def reverse_conversion(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_alter_material_material_type_alter_testresult_points'),
    ]

    operations = [
        migrations.RunPython(convert_points_to_percentage, reverse_conversion),
    ]
