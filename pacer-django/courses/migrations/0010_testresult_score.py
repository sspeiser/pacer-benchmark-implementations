# Generated migration: Convert TestResult.points (IntegerField) to TestResult.score (FloatField, percentage).

from __future__ import annotations

from django.db import migrations, models


# Divisor map: test running_number → original scale maximum
TEST_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps: Any, schema_editor: Any) -> None:
    """
    Convert existing TestResult.points values to percentages.

    For each result with a non-null points value, look up the test's
    running_number in the divisor map and compute:
        score = (points / divisor) * 100

    Results whose test number is not in the map (outside 1-6) are left
    unconverted and printed as a warning.
    """
    from typing import Any

    TestResult = apps.get_model("courses", "TestResult")
    TestRegistration = apps.get_model("courses", "TestRegistration")

    # Build a lookup: test_id → running_number
    Test = apps.get_model("courses", "Test")
    test_numbers: dict[int, int] = {
        t.id: t.running_number for t in Test.objects.all()
    }

    converted = 0
    skipped_unknown = 0
    skipped_out_of_range = 0

    for result in TestResult.objects.filter(points__isnull=False).iterator():
        reg = result.test_registration
        test_id = reg.test_id
        running_number = test_numbers.get(test_id)
        divisor = TEST_DIVISORS.get(running_number) if running_number is not None else None

        if divisor is None:
            # Unknown test number — cannot convert safely
            skipped_unknown += 1
            print(
                f"WARNING: TestResult id={result.id} (registration id={reg.id}, "
                f"test id={test_id}, running_number={running_number}) has no known divisor. "
                f"Skipping conversion."
            )
            continue

        new_score = round((result.points / divisor) * 100.0, 2)
        result.score = new_score
        result.points = None  # Clear old field; it will be dropped by the schema migration
        result.save(update_fields=["score", "points"])
        converted += 1

        if new_score < 0 or new_score > 100:
            skipped_out_of_range += 1
            print(
                f"WARNING: TestResult id={result.id} converted to {new_score}% which is "
                f"outside 0-100 range (points={result.points}, test #{running_number}). "
                f"Value stored as-is — this indicates a data-quality issue."
            )

    print(f"Migration complete: {converted} converted, {skipped_unknown} skipped (unknown scale), {skipped_out_of_range} out-of-range.")


def reverse_convert(apps: Any, schema_editor: Any) -> None:
    """
    Reverse is not meaningfully supported — we cannot recover the original
    integer points from a rounded percentage. This is a one-way migration.
    We just null out scores so the schema reversal doesn't crash.
    """
    from typing import Any

    TestResult = apps.get_model("courses", "TestResult")
    # Nothing to reverse meaningfully; leave score data as-is


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # 1. Add the new 'score' column (nullable, so no default needed)
        migrations.AddField(
            model_name="testresult",
            name="score",
            field=models.FloatField(
                blank=True,
                help_text="Score as percentage (0-100)",
                null=True,
            ),
        ),
        # 2. Convert existing data while both columns exist
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=migrations.RunPython.noop,
        ),
        # 3. Remove the old 'points' column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
