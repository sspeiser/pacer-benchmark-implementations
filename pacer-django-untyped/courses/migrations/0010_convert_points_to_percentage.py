
# Convert test result points to percentage (0-100).
# Tests 1, 2, 4, 5 were graded out of 60; tests 3 and 6 out of 30.


def convert_points_to_percentage(apps, schema_editor):
    """Convert existing integer points to percentage (0-100)."""
    TestResult = apps.get_model("courses", "TestResult")

    # Divisor map: test running_number -> max_points for that test
    DIVISORS = {
        1: 60,
        2: 60,
        3: 30,
        4: 60,
        5: 60,
        6: 30,
    }

    results = TestResult.objects.exclude(points__isnull=True)

    for result in results:
        test_number = result.test_registration.test.running_number
        divisor = DIVISORS.get(test_number)

        if divisor is None:
            # Test number outside known range — leave unconverted, surface warning
            print(
                f"WARNING: Unconvertible result (id={result.id}, "
                f"registration_id={result.test_registration_id}, "
                f"test_number={test_number}, points={result.points}) - "
                f"no known divisor"
            )
            continue

        # Apply formula: percentage = points / divisor * 100
        pct = (result.points / divisor) * 100.0

        # Store the converted value
        result.score_percent = pct
        result.save()


def reverse_convert(apps, schema_editor):
    """Reverse migration (not really useful, but required)."""
    TestResult = apps.get_model("courses", "TestResult")
    # Nothing to reverse cleanly since we dropped points data.
    pass


from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
    ]

    operations = [
        # Step 1: add the new nullable field
        migrations.AddField(
            model_name='testresult',
            name='score_percent',
            field=models.FloatField(blank=True, null=True, verbose_name='Score (%)'),
        ),
        # Step 2: run data migration (converts points → score_percent)
        migrations.RunPython(
            code=convert_points_to_percentage,
            reverse_code=reverse_convert,
        ),
        # Step 3: remove the old field
        migrations.RemoveField(
            model_name='testresult',
            name='points',
        ),
    ]
