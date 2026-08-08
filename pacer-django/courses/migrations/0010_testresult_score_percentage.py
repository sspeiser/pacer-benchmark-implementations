"""
Convert TestResult.points (unscaled integer) to TestResult.score (0-100 percentage).

One-time historical migration: every existing score is divided by the scale for
its test's sequence number (1-6) and multiplied by 100. Results with no score
stay null. Results on tests outside the known range 1-6, and results that
convert to a value outside 0-100, are left/store as-is and surfaced via a
printed warning for manual review.
"""

from django.db import migrations, models

# Historical scale per test sequence number (test 1, 2, 4, 5: 60 pts; 3, 6: 30 pts).
SCALES = {1: 60.0, 2: 60.0, 3: 30.0, 4: 60.0, 5: 60.0, 6: 30.0}


def convert_points_to_percentage(apps, schema_editor):
    """Convert legacy points values to percentages (one-time, idempotent via migration record)."""
    TestResult = apps.get_model("courses", "TestResult")
    results = TestResult.objects.filter(score__isnull=False).select_related(
        "test_registration__test"
    )
    for result in results:
        registration = result.test_registration
        test_number = registration.test.running_number
        divisor = SCALES.get(test_number)
        if divisor is None:
            print(
                f"WARNING: TestResult id={result.id} (user "
                f"{registration.user_id}, test number {test_number}) has no known "
                f"scale; score left unconverted for manual review."
            )
            continue
        percentage = result.score / divisor * 100
        if not 0 <= percentage <= 100:
            print(
                f"WARNING: TestResult id={result.id} (user {registration.user_id}, "
                f"test number {test_number}) converts to {percentage}, which is "
                f"outside 0-100; value stored as-is for manual review."
            )
        result.score = percentage
        result.save(update_fields=["score"])


class Migration(migrations.Migration):
    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="score",
        ),
        migrations.AlterField(
            model_name="testresult",
            name="score",
            field=models.FloatField(
                blank=True,
                help_text="Score as a percentage from 0 to 100 (may be fractional)",
                null=True,
            ),
        ),
        migrations.RunPython(
            convert_points_to_percentage, reverse_code=migrations.RunPython.noop
        ),
    ]
