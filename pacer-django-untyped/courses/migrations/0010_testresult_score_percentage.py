# Convert TestResult points to percentage scores.

# Historically, test scores were stored as raw points whose scale depended on
# the test's position within its course (tests 1, 2, 4, 5 out of 60; tests 3
# and 6 out of 30). Scores are now stored directly as a 0-100 percentage, so
# this migration renames the field and converts pre-existing rows in place.

from django.db import migrations, models

# Divisor for each test number (position of the test within its course).
TEST_SCALES = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    results = (
        TestResult.objects.select_related("test_registration__test").iterator()
    )
    for result in results:
        if result.score is None:
            # No recorded score stays null; the migration does not invent one.
            continue

        test_number = result.test_registration.test.running_number
        divisor = TEST_SCALES.get(test_number)

        if divisor is None:
            # No known scale for this test number — leave unconverted rather
            # than guessing, and surface it for review by hand.
            print(
                f"WARNING: TestResult {result.id} (test #{test_number}, "
                f"score {result.score}) has no known scale — left unconverted "
                "for manual review."
            )
            continue

        percentage = result.score / divisor * 100

        if not (0 <= percentage <= 100):
            # The score was never on the scale it claims. Do not clamp it:
            # store what comes out and surface it, preserving the evidence.
            print(
                f"WARNING: TestResult {result.id} (test #{test_number}, "
                f"score {result.score}) converts to {percentage} which is "
                "outside 0-100 — stored as-is for manual review."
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
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
