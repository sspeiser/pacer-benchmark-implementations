from __future__ import annotations

from django.db import migrations, models

# Historical, per-test-number divisor used only to convert the old unscaled
# "points" values into a 0-100 percentage. Tests 1, 2, 4, 5 were graded out of
# 60; tests 3 and 6 out of 30.
POINTS_DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    unconverted = []
    out_of_range = []

    results = TestResult.objects.select_related(
        "test_registration__test"
    ).all()

    for result in results:
        if result.points is None:
            # No recorded score stays null; never invent a value.
            continue

        running_number = result.test_registration.test.running_number
        divisor = POINTS_DIVISORS.get(running_number)

        if divisor is None:
            # No known scale for this test number: leave the value unconverted
            # rather than guessing, and flag it for review by hand.
            result.percentage = float(result.points)
            result.save(update_fields=["percentage"])
            unconverted.append((result.pk, running_number, result.points))
            continue

        percentage = result.points * 100 / divisor
        result.percentage = percentage
        result.save(update_fields=["percentage"])

        if percentage < 0 or percentage > 100:
            # The score was never on the scale it claims. Do not clamp; store
            # what the formula produces and surface it as a data-quality issue.
            out_of_range.append((result.pk, running_number, result.points, percentage))

    if unconverted:
        print(
            "\nWARNING: test results with an unknown test number were left "
            "unconverted (review by hand):"
        )
        for pk, running_number, points in unconverted:
            print(
                f"  TestResult pk={pk}: test number {running_number} has no "
                f"known scale (points={points})"
            )

    if out_of_range:
        print(
            "\nWARNING: test results converted to a value outside 0-100 "
            "(review by hand):"
        )
        for pk, running_number, points, percentage in out_of_range:
            print(
                f"  TestResult pk={pk}: test number {running_number}, "
                f"points={points} -> {percentage}%"
            )


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.RunPython(points_to_percentage, noop),
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
