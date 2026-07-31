# Migration: Convert test result points to percentage (0-100).

from django.db import migrations, models


# Divisor map: test running_number -> max points for that test
POINTS_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """
    Convert existing TestResult.points to percentage (0-100).

    For each result with a non-null points value, look up the test's
    running_number and divide by the known divisor, then multiply by 100.

    Results whose test number is not in the divisor map are left unconverted
    (percentage stays NULL) and a warning is printed.
    Results that convert to a value outside 0-100 are stored as-is (not clamped)
    and a warning is printed so the data issue is visible.
    """
    TestResult = apps.get_model("courses", "TestResult")

    # We need to walk each result, find its test's running_number via
    # test_registration -> test, and apply the divisor.
    results = TestResult.objects.all().select_related(
        "test_registration__test"
    )

    converted_count = 0
    skipped_unknown_test = []
    skipped_out_of_range = []
    null_points = 0

    for result in results:
        if result.points is None:
            null_points += 1
            continue

        test = result.test_registration.test
        running_number = test.running_number

        if running_number not in POINTS_DIVISORS:
            skipped_unknown_test.append(
                f"TestResult id={result.id} (test #{running_number}, "
                f"points={result.points}) — no known divisor, leaving unconverted"
            )
            continue

        divisor = POINTS_DIVISORS[running_number]
        percentage = (result.points / divisor) * 100.0

        if percentage < 0 or percentage > 100:
            skipped_out_of_range.append(
                f"TestResult id={result.id} (test #{running_number}, "
                f"points={result.points}) — converts to {percentage}%, "
                f"outside 0-100 range, stored as-is"
            )

        result.percentage = percentage
        result.save(update_fields=["percentage"])
        converted_count += 1

    print(f"Points → Percentage migration:")
    print(f"  Converted: {converted_count} rows")
    print(f"  Null points (skipped): {null_points} rows")
    if skipped_unknown_test:
        print(f"  Unknown test number ({len(skipped_unknown_test)} rows):")
        for msg in skipped_unknown_test:
            print(f"    WARNING: {msg}")
    if skipped_out_of_range:
        print(f"  Out of range ({len(skipped_out_of_range)} rows):")
        for msg in skipped_out_of_range:
            print(f"    WARNING: {msg}")


def reverse_conversion(apps, schema_editor):
    """
    Reverse: convert percentage back to an integer points value.

    This is a best-effort reverse; fractional percentages will lose precision.
    """
    TestResult = apps.get_model("courses", "TestResult")

    results = TestResult.objects.all().select_related(
        "test_registration__test"
    )

    for result in results:
        if result.percentage is None:
            continue

        test = result.test_registration.test
        running_number = test.running_number

        if running_number not in POINTS_DIVISORS:
            # Can't reverse without knowing the scale; store as-is integer
            result.points = int(result.percentage)
        else:
            divisor = POINTS_DIVISORS[running_number]
            result.points = round(result.percentage * divisor / 100.0)

        result.save(update_fields=["points"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: Add the new percentage field (nullable, so both coexist)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(
                blank=True,
                help_text="Score as a percentage (0-100)",
                null=True,
            ),
        ),
        # Step 2: Convert existing data
        migrations.RunPython(convert_points_to_percentage, reverse_conversion),
        # Step 3: Remove the old points field
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
        # Also capture the material_type change that Django detected
        migrations.AlterField(
            model_name="material",
            name="material_type",
            field=models.CharField(
                choices=[
                    ("VIDEO", "Video"),
                    ("BOOK", "Book"),
                    ("TEXT", "Text"),
                    ("ARTICLE", "Article"),
                    ("EXERCISE", "Exercise"),
                    ("QUIZ", "Quiz"),
                    ("WORKBOOK", "Workbook"),
                    ("OTHER", "Other"),
                ],
                max_length=20,
            ),
        ),
    ]
