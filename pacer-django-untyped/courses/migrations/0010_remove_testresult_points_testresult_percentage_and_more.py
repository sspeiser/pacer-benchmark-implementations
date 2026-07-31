# Test results: points → percentage conversion.
#
# Tests 1, 2, 4, 5 were graded out of 60; tests 3 and 6 out of 30.
# This migration converts stored raw points to a 0–100 percentage so that
# scores are comparable across tests without external knowledge of a scale.

from django.db import migrations, models


DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    TestRegistration = apps.get_model("courses", "TestRegistration")

    # Bulk fetch registrations with their test running_number in one query
    results = TestResult.objects.filter(points__isnull=False).select_related(
        "test_registration__test"
    )

    updates_ok = []
    warnings_unknown_test = []
    warnings_out_of_range = []

    for result in results:
        test_running_number = result.test_registration.test.running_number
        divisor = DIVISORS.get(test_running_number)

        if divisor is None:
            # Test number outside 1-6 — no known scale; leave unconverted (null).
            warnings_unknown_test.append(
                f"TestResult id={result.id}: test #{test_running_number} "
                f"has no known scale (points={result.points})"
            )
            updates_ok.append(("SET percentage = NULL", result))
            continue

        new_percentage = (result.points / divisor) * 100.0

        if new_percentage < 0 or new_percentage > 100:
            warnings_out_of_range.append(
                f"TestResult id={result.id}: test #{test_running_number} "
                f"points={result.points} converts to {new_percentage}% (out of 0-100)"
            )

        updates_ok.append((new_percentage, result))

    # Apply updates in bulk where possible, but handle NULL separately
    for value_or_null, result in updates_ok:
        if value_or_null == "SET percentage = NULL":
            result.percentage = None
        else:
            result.percentage = value_or_null
        result.save(update_fields=["percentage"])

    # Surface warnings
    for msg in warnings_unknown_test:
        print(f"WARNING (unknown test scale): {msg}")
    for msg in warnings_out_of_range:
        print(f"WARNING (out-of-range conversion): {msg}")


def reverse_convert(apps, schema_editor):
    """Reverse is not meaningfully supported — percentage cannot be recovered to the original points without knowing the divisor."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # 1. Add new percentage field (nullable, so no default needed)
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        # 2. Convert data: points → percentage
        migrations.RunPython(convert_points_to_percentage, reverse_convert),
        # 3. Remove old points field
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
        # Unrelated schema change from Django's auto-detection
        migrations.AlterField(
            model_name="material",
            name="material_type",
            field=models.CharField(choices=[('VIDEO', 'Video'), ('BOOK', 'Book'), ('TEXT', 'Text'), ('ARTICLE', 'Article'), ('EXERCISE', 'Exercise'), ('QUIZ', 'Quiz'), ('WORKBOOK', 'Workbook'), ('OTHER', 'Other')], max_length=20),
        ),
    ]
