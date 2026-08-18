from decimal import Decimal

from django.db import migrations, models

# Known point scales per test number (position of the test within its course).
# Tests 1, 2, 4, 5 were graded out of 60 points; tests 3 and 6 out of 30.
TEST_SCALES = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_score(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")

    for result in TestResult.objects.select_related(
        "test_registration__user", "test_registration__test"
    ).iterator():
        if result.points is None:
            continue

        test = result.test_registration.test
        username = result.test_registration.user.username
        scale = TEST_SCALES.get(test.running_number)

        if scale is None:
            print(
                f"WARNING: test result for {username} on test "
                f"#{test.running_number}: {result.points} points could not be "
                f"converted (no known scale for this test number). "
                f"Left as null in the new score field; review by hand."
            )
            continue

        score = (Decimal(result.points) * 100 / Decimal(scale)).quantize(
            Decimal("0.000001")
        )
        if score < 0 or score > 100:
            print(
                f"WARNING: test result for {username} on test "
                f"#{test.running_number}: {result.points} points converts to "
                f"{score}%, which is outside 0-100. Stored as-is (not clamped); "
                f"review by hand."
            )

        result.score = score
        result.save(update_fields=["score"])


class Migration(migrations.Migration):
    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.AddField(
            model_name="testresult",
            name="score",
            field=models.DecimalField(
                blank=True, decimal_places=6, max_digits=10, null=True
            ),
        ),
        migrations.RunPython(
            convert_points_to_score, reverse_code=migrations.RunPython.noop
        ),
        migrations.RemoveField(model_name="testresult", name="points"),
    ]
