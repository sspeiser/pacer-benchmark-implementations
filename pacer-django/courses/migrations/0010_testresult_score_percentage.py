"""
Convert TestResult points to a percentage score.

One-time historical migration: every existing points value is converted to a
percentage by dividing by the scale for its test's sequence number and
multiplying by 100. Results with no recorded points stay null; results whose
test number has no known scale, or that convert to a value outside 0-100, are
surfaced with a printed warning rather than being guessed at or clamped.
"""

from __future__ import annotations

import sys

from django.db import migrations, models

# Scale (in points) each test was graded out of, keyed by test sequence number.
TEST_SCALES: dict[int, int] = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor) -> None:
    """Convert existing points values to percentages in the score column."""
    TestResult = apps.get_model("courses", "TestResult")

    results = list(
        TestResult.objects.select_related("test_registration__test").all()
    )

    warnings: list[str] = []
    for result in results:
        if result.points is None:
            # No recorded score: stays null, migration invents nothing.
            continue

        test_number = result.test_registration.test.running_number
        divisor = TEST_SCALES.get(test_number)

        if divisor is None:
            # No known scale for this test number: leave unconverted so the
            # value is not lost, but surface it for review by hand.
            warnings.append(
                f"TestResult id={result.id} (test number {test_number}): "
                f"no known scale, points value {result.points} left unconverted"
            )
            result.score = result.points
            continue

        score = result.points / divisor * 100
        if not 0 <= score <= 100:
            # Score was never on the claimed scale: store what the formula
            # yields (do not clamp) and surface it as a data-quality problem.
            warnings.append(
                f"TestResult id={result.id} (test number {test_number}): "
                f"points {result.points} converts to {score}, outside 0-100"
            )
        result.score = score

    if results:
        TestResult.objects.bulk_update(results, ["score"])

    if warnings:
        print(
            "WARNING: test result score conversion issues (review manually):",
            file=sys.stderr,
        )
        for warning in warnings:
            print(f"  {warning}", file=sys.stderr)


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
            convert_points_to_percentage, migrations.RunPython.noop
        ),
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
