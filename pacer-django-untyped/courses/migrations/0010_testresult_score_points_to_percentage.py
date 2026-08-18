from decimal import Decimal

import django.db.models as models
from django.db import migrations

# Known grading scales by test number (position within the course):
# tests 1, 2, 4 and 5 were graded out of 60 points; tests 3 and 6 out of 30.
POINTS_DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    results = (
        TestResult.objects.filter(score__isnull=False)
        .select_related("test_registration__test")
        .order_by("id")
    )
    for result in results:
        test = result.test_registration.test
        running_number = test.running_number
        user_id = result.test_registration.user_id
        divisor = POINTS_DIVISORS.get(running_number)
        if divisor is None:
            print(
                f"WARNING: test result id={result.pk} (user id={user_id}) "
                f"references test with number {running_number}, which has no "
                f"known scale, and was left unconverted. Review by hand: "
                f"current value is {result.score}."
            )
            continue
        converted = Decimal(result.score) / divisor * 100
        if converted < 0 or converted > 100:
            print(
                f"WARNING: test result id={result.pk} (user id={user_id}) had "
                f"{result.score} points on test {running_number} (scale {divisor}), "
                f"which converts to {converted}%, outside 0-100. The converted "
                f"value was stored as-is; review by hand."
            )
        result.score = float(converted)
        result.save(update_fields=["score"])


def revert(apps, schema_editor):
    # There is no reverse mapping: the original scales are gone.
    print(
        "WARNING: reverting test scores was not possible, the original "
        "points scales were not stored."
    )


class Migration(migrations.Migration):
    atomic = False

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
                help_text="Score as a percentage (0-100, fractional allowed)",
                null=True,
            ),
        ),
        migrations.RunPython(convert_points_to_percentage, revert),
    ]
