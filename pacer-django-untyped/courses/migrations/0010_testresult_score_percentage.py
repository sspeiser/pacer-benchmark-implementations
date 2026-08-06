# Generated for the points -> percentage conversion of TestResult scores.

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import migrations, models

# Historical scale each test used to be graded out of, keyed by the test's
# running_number (its 1-indexed position within its course).
LEGACY_DIVISORS = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    results = TestResult.objects.select_related(
        "test_registration__test"
    ).filter(score__isnull=False)

    warnings = []

    for result in results:
        running_number = result.test_registration.test.running_number
        divisor = LEGACY_DIVISORS.get(running_number)

        if divisor is None:
            warnings.append(
                "TestResult id=%s: test running_number=%s has no known "
                "legacy scale; left unconverted (score=%s)."
                % (result.id, running_number, result.score)
            )
            continue

        converted = result.score / divisor * 100

        if converted < 0 or converted > 100:
            warnings.append(
                "TestResult id=%s: converted score %s is outside 0-100 "
                "(original=%s, test running_number=%s, divisor=%s); "
                "stored as-is for review."
                % (result.id, converted, result.score, running_number, divisor)
            )

        result.score = converted
        result.save(update_fields=["score"])

    if warnings:
        print(
            "\n".join(
                [
                    "",
                    "WARNING: test result points->percentage migration found "
                    "data that needs manual review:",
                ]
                + ["  - " + w for w in warnings]
            )
        )


def convert_percentage_to_points(apps, schema_editor):
    # Not reversible: the original per-test scale is not recoverable.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="score",
        ),
        migrations.AlterField(
            model_name="testresult",
            name="score",
            field=models.FloatField(
                blank=True,
                help_text="Score as a percentage (0-100)",
                null=True,
                validators=[MinValueValidator(0), MaxValueValidator(100)],
            ),
        ),
        migrations.RunPython(
            convert_points_to_percentage,
            convert_percentage_to_points,
        ),
    ]
