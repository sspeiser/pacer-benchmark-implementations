"""One-time migration: convert historical test points to a 0-100 score.

Points were recorded unscaled; the actual scale was per test number:
tests 1, 2, 4, 5 out of 60; tests 3, 6 out of 30. This converts
existing rows (points / divisor * 100) into the new ``score`` field.

Rows with a test number outside 1-6 have no known scale and are left
unconverted (score stays NULL). Rows that convert to a value outside
0-100 are stored as-is (not clamped) and printed for review.
"""

import sys

from django.db import migrations, models

# Divisor per test running_number
TEST_SCALES = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_score(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    for result in TestResult.objects.select_related(
        "test_registration__test", "test_registration__user"
    ).all():
        if result.points is None:
            continue  # Not yet graded — do not invent a value

        test_number = result.test_registration.test.running_number
        divisor = TEST_SCALES.get(test_number)
        if divisor is None:
            print(
                f"WARNING: test_result id={result.pk} "
                f"(user_id={result.test_registration.user_id}, "
                f"test_number={test_number}) has no known scale; "
                f"left unconverted with {result.points} points",
                file=sys.stderr,
            )
            continue

        score = result.points / divisor * 100
        if not (0 <= score <= 100):
            print(
                f"WARNING: test_result id={result.pk} "
                f"(user_id={result.test_registration.user_id}, "
                f"test_number={test_number}) converted to {score}, "
                f"outside 0-100 ({result.points} points / {divisor}); "
                f"stored unclamped, review needed",
                file=sys.stderr,
            )

        result.score = score
        result.save(update_fields=["score"])

    print(
        "courses: converted historical test points to score (percentage).",
        file=sys.stderr,
    )


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.AddField(
            model_name="testresult",
            name="score",
            field=models.FloatField(
                blank=True,
                help_text="Score as a percentage (0-100)",
                null=True,
            ),
        ),
        migrations.RunPython(
            convert_points_to_score, migrations.RunPython.noop
        ),
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
