# Generated migration: rename points → percentage, convert to FloatField, migrate data.

from __future__ import annotations

from typing import Any

from django.db import migrations, models

TEST_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps: Any, schema_editor: Any) -> None:
    """Convert existing TestResult percentage values (formerly points) to real percentages."""
    TestResult = apps.get_model("courses", "TestResult")

    # After RenameField('points' → 'percentage') + AlterField(IntegerField → FloatField),
    # old integer point values are sitting in 'percentage' as integers.
    results = list(
        TestResult.objects.filter(percentage__isnull=False).select_related(
            "test_registration__test"
        )
    )

    for result in results:
        if result.percentage is None:
            continue  # null scores stay null

        old_points = int(result.percentage)

        test_number = result.test_registration.test.running_number
        divisor = TEST_DIVISORS.get(test_number)

        if divisor is None:
            print(
                f"WARNING: TestResult id={result.id} references test #{test_number} "
                f"(Test id={result.test_registration.test_id}) which has no known scale. "
                f"Leaving unconverted (current value: {old_points})."
            )
            continue

        new_value = old_points / divisor * 100.0

        if new_value < 0 or new_value > 100:
            print(
                f"WARNING: TestResult id={result.id} converts to {new_value:.4f}%% — "
                f"outside 0-100 range with test #{test_number} (divisor={divisor}). "
                f"Original value was {old_points}. Storing unclamped."
            )
        result.percentage = new_value

    TestResult.objects.bulk_update(results, ["percentage"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        # Step 1: Rename 'points' to 'percentage'.
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="percentage",
        ),
        # Step 2: Change type from IntegerField to FloatField.
        migrations.AlterField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        # Step 3: Data migration — old integer points are now in 'percentage', convert them.
        migrations.RunPython(
            convert_points_to_percentage,
            reverse_code=lambda apps, schema_editor: None,
        ),
    ]
