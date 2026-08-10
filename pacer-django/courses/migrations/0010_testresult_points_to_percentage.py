from __future__ import annotations

from django.db import migrations, models

# Historical grading scales by test running number. Tests outside this map have
# no known scale and are left unconverted for manual review.
DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    results = TestResult.objects.exclude(score_percent__isnull=True).select_related(
        "test_registration__test"
    )
    for result in results:
        running_number = result.test_registration.test.running_number
        divisor = DIVISORS.get(running_number)
        if divisor is None:
            print(
                f"WARNING: TestResult id={result.pk} belongs to test number "
                f"{running_number}, which has no known scale; "
                f"points value {result.score_percent} left unconverted for manual review."
            )
            continue
        percentage = result.score_percent / divisor * 100
        if not 0 <= percentage <= 100:
            print(
                f"WARNING: TestResult id={result.pk} (test number {running_number}, "
                f"points {result.score_percent}) converts to {percentage}, which is "
                f"outside 0-100; stored as-is for manual review."
            )
        result.score_percent = percentage
        result.save(update_fields=["score_percent"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="score_percent",
        ),
        migrations.AlterField(
            model_name="testresult",
            name="score_percent",
            field=models.FloatField(
                blank=True, help_text="Score as a percentage (0-100)", null=True
            ),
        ),
        migrations.RunPython(
            convert_points_to_percentage, migrations.RunPython.noop
        ),
    ]
