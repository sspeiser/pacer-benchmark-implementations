# Migration: rename TestResult.points → score_percentage with data conversion.

from decimal import Decimal, InvalidOperation

from django.db import migrations, models


TEST_SCORE_DIVISORS = {
    1: 60,   # test 1 out of 60
    2: 60,   # test 2 out of 60
    3: 30,   # test 3 out of 30
    4: 60,   # test 4 out of 60
    5: 60,   # test 5 out of 60
    6: 30,   # test 6 out of 30
}


def convert_points_to_percentage(apps, schema_editor):
    """
    Convert existing TestResult.points values to score_percentage.

    Each test's divisor is looked up by the test's running_number (sequential
    position within its course). Null scores stay null. Out-of-range test
    numbers are left unconverted with a warning. Values that land outside
    0-100 after conversion are kept as-is and surfaced for review.
    """
    TestResult = apps.get_model("courses", "TestResult")

    # Gather all results in two queries to avoid N+1
    results_with_scores = (
        TestResult.objects.filter(points__isnull=False)
        .select_related("test_registration__test")
    )

    warnings = []

    for result in results_with_scores:
        test = result.test_registration.test
        running_number = test.running_number

        divisor = TEST_SCORE_DIVISORS.get(running_number)
        if divisor is None:
            # Test number not in our known scale — leave unconverted
            warnings.append(
                f"TestResult id={result.id}: test running_number={running_number} "
                f"has no known divisor. Left unconverted."
            )
            continue

        raw_points = result.points
        percentage = Decimal(str(raw_points)) / Decimal(str(divisor)) * Decimal("100")

        # Check for unreasonable values (out of 0-100 range)
        if percentage < 0 or percentage > 100:
            warnings.append(
                f"TestResult id={result.id}: points={raw_points} on test "
                f"#{running_number} (divisor {divisor}) converts to {percentage}% — "
                f"outside 0-100 range. Stored as-is."
            )

        result.score_percentage = percentage
        result.save(update_fields=["score_percentage"])

    for w in warnings:
        print(w)


def reverse_convert(apps, schema_editor):
    """No-op reverse — we cannot reliably guess the original divisor."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # 1. Add nullable score_percentage alongside existing points
        migrations.AddField(
            model_name="testresult",
            name="score_percentage",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text="Score as a percentage (0-100).",
                max_digits=5,
                null=True,
            ),
        ),
        # 2. Data migration: convert points → score_percentage
        migrations.RunPython(convert_points_to_percentage, reverse_convert),
        # 3. Drop the old points column
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
        # Extra alter detected by makemigrations — Material.material_type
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
