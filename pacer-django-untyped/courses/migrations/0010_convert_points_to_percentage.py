# Convert test result points to percentage scores.

from django.db import migrations, models


TEST_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """Convert existing points values to percentage (0-100)."""
    TestResult = apps.get_model("courses", "TestResult")
    Test = apps.get_model("courses", "Test")

    results = TestResult.objects.filter(points__isnull=False).select_related(
        "test_registration__test"
    )

    converted_count = 0
    skipped_unknown_test = []
    skipped_out_of_range = []

    for result in results:
        test_number = result.test_registration.test.running_number
        old_points = result.points

        if test_number not in TEST_DIVISORS:
            skipped_unknown_test.append(
                f"TestResult id={result.id}: test #{test_number} has no known divisor, "
                f"points={old_points} left unconverted"
            )
            continue

        divisor = TEST_DIVISORS[test_number]
        percentage = old_points / divisor * 100

        if percentage < 0 or percentage > 100:
            skipped_out_of_range.append(
                f"TestResult id={result.id}: test #{test_number}, "
                f"points={old_points} -> {percentage}% is outside 0-100, "
                f"stored anyway so it can be surfaced to the instructor"
            )

        result.score = percentage
        # Clear the old points column so we don't double-convert
        result.points = None
        result.save(update_fields=["score", "points"])
        converted_count += 1

    if skipped_unknown_test:
        print(f"\nWARNING: {len(skipped_unknown_test)} result(s) with unknown test number:")
        for msg in skipped_unknown_test:
            print(f"  {msg}")

    if skipped_out_of_range:
        print(
            f"\nWARNING: {len(skipped_out_of_range)} result(s) converted to value outside 0-100:"
        )
        for msg in skipped_out_of_range:
            print(f"  {msg}")

    print(f"\nConverted {converted_count} test result(s) from points to percentage.")


def reverse_convert(apps, schema_editor):
    """Reverse is not supported — percentages cannot be reliably mapped back to points."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Add the new score column (nullable so we can fill it during data migration)
        migrations.AddField(
            model_name="testresult",
            name="score",
            field=models.FloatField(blank=True, null=True),
            preserve_default=False,
        ),
        # Run the data migration to convert points -> percentage
        migrations.RunPython(convert_points_to_percentage, reverse_convert),
        # Drop the old points column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
