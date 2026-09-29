"""
One-time historical migration: convert unscaled test-result points to
percentages (0-100).

Every existing result's points value is divided by the scale for its test's
position within the course, then multiplied by 100:

- Tests 1, 2, 4, 5: graded out of 60 points
- Tests 3, 6: graded out of 30 points

Results with no recorded score stay null. Results whose test number has no
known scale are left unconverted (and reported), rather than guessed.
Results that convert to a value outside 0-100 are stored as the formula
yields (not clamped) and reported for manual review.
"""

from __future__ import annotations

from django.db import migrations, models

# Known scales per test position within a course.
DIVISORS: dict[int, int] = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor) -> None:
    TestResult = apps.get_model("courses", "TestResult")

    warnings: list[str] = []
    for result in TestResult.objects.select_related(
        "test_registration__test"
    ).order_by("id"):
        value = result.percentage
        if value is None:
            # Not yet graded: stay null.
            continue

        test = result.test_registration.test
        divisor = DIVISORS.get(test.running_number)
        if divisor is None:
            warnings.append(
                f"TestResult {result.pk} (test #{test.running_number}, "
                f"'{test.title}'): no known scale, left unconverted at {value}"
            )
            continue

        converted = value / divisor * 100
        if not 0 <= converted <= 100:
            warnings.append(
                f"TestResult {result.pk} (test #{test.running_number}, "
                f"'{test.title}'): {value} / {divisor} * 100 = {converted} is "
                f"outside 0-100; stored as-is, review by hand"
            )

        result.percentage = converted
        result.save(update_fields=["percentage"])

    if warnings:
        print(
            "WARNING: test-result percentage conversion found rows needing "
            "review:"
        )
        for warning in warnings:
            print(f"WARNING: {warning}")


def convert_points_to_percentage_noop(apps, schema_editor) -> None:
    """No-op reverse: the percentage semantics are a permanent change."""
    return None


class Migration(migrations.Migration):
    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="percentage",
        ),
        migrations.AlterField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(
                blank=True,
                help_text="Score as a percentage (0-100), may be fractional",
                null=True,
            ),
        ),
        migrations.RunPython(
            convert_points_to_percentage,
            convert_points_to_percentage_noop,
        ),
    ]
