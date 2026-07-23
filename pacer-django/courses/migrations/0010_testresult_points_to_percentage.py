from __future__ import annotations

from django.db import migrations, models

# Historical scale: points were graded out of these maxima, keyed by the
# test's running_number within its course.
DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    unconverted_out_of_range: list[str] = []
    converted_out_of_bounds: list[str] = []

    results = TestResult.objects.select_related(
        "test_registration__test"
    ).all()

    for result in results:
        raw = result.percentage
        if raw is None:
            # Not yet graded: leave null, do not invent a value.
            continue

        running_number = result.test_registration.test.running_number
        divisor = DIVISORS.get(running_number)

        if divisor is None:
            # No known scale for this test number: leave the value untouched
            # rather than guessing, and surface it for manual review.
            unconverted_out_of_range.append(
                f"  TestResult id={result.id}: test number {running_number} "
                f"has no known scale; left unconverted (value={raw})."
            )
            continue

        percentage = raw / divisor * 100

        if percentage < 0 or percentage > 100:
            # The score was never on the scale it claims. Do not clamp; store
            # what the formula produces and surface it.
            converted_out_of_bounds.append(
                f"  TestResult id={result.id}: test number {running_number}, "
                f"points {raw} converts to {percentage} (outside 0-100)."
            )

        result.percentage = percentage
        result.save(update_fields=["percentage"])

    if unconverted_out_of_range:
        print(
            "\n[points->percentage] Rows with an unmapped test number were left "
            "UNCONVERTED and need manual review:"
        )
        for line in unconverted_out_of_range:
            print(line)

    if converted_out_of_bounds:
        print(
            "\n[points->percentage] Rows that converted to a value outside 0-100 "
            "(a data-quality problem, NOT clamped):"
        )
        for line in converted_out_of_bounds:
            print(line)


def noop(apps, schema_editor):
    pass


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
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.RunPython(points_to_percentage, noop),
    ]
