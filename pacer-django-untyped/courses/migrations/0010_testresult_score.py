# One-time conversion of legacy unscaled points to a 0-100 percentage.

from django.db import migrations, models

# Scale (divisor) per test number within the course, from the legacy
# tribal-knowledge grading scales.
POINTS_DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_score(apps, schema_editor):
    test_result = apps.get_model("courses", "TestResult")
    for result in test_result.objects.select_related(
        "test_registration__test"
    ).order_by("pk"):
        points = result.points
        if points is None:
            continue
        test = result.test_registration.test
        test_number = test.running_number
        divisor = POINTS_DIVISORS.get(test_number)
        if divisor is None:
            print(
                f"WARNING: test result {result.pk} (test number {test_number}, "
                f"{test}): no known scale for this test number; value left "
                f"unconverted (raw {points}). Review by hand."
            )
            result.score = points
            result.save()
            continue
        score = points / divisor * 100.0
        if score < 0 or score > 100:
            print(
                f"WARNING: test result {result.pk} (test number {test_number}, "
                f"{test}): {points} points converts to {score}, outside 0-100. "
                f"Stored as-is; review by hand."
            )
        result.score = score
        result.save()


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
    ]

    operations = [
        migrations.AddField(
            model_name='testresult',
            name='score',
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.RunPython(convert_points_to_score, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name='testresult',
            name='points',
        ),
    ]
