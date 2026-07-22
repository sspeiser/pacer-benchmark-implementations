from django.db import migrations, models

TEST_SCALES = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def points_to_percentage(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    unconverted = []
    out_of_range = []

    results = TestResult.objects.select_related(
        "test_registration__test"
    ).exclude(points=None)

    for result in results:
        number = result.test_registration.test.running_number
        divisor = TEST_SCALES.get(number)
        if divisor is None:
            result.score_percentage = result.points
            unconverted.append((result.id, number, result.points))
        else:
            result.score_percentage = result.points / divisor * 100
            if not 0 <= result.score_percentage <= 100:
                out_of_range.append((result.id, number, result.score_percentage))
        result.save(update_fields=["score_percentage"])

    for result_id, number, points in unconverted:
        print(
            f"WARNING: test result {result_id} belongs to test number {number}, "
            f"which has no known scale — left unconverted at {points}. "
            "Review by hand."
        )
    for result_id, number, percentage in out_of_range:
        print(
            f"WARNING: test result {result_id} (test number {number}) converts to "
            f"{percentage}, outside 0-100. Stored unclamped. Review by hand."
        )


def percentage_to_points(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    for result in TestResult.objects.select_related(
        "test_registration__test"
    ).exclude(score_percentage=None):
        divisor = TEST_SCALES.get(result.test_registration.test.running_number)
        if divisor is None:
            result.points = int(result.score_percentage)
        else:
            result.points = round(result.score_percentage / 100 * divisor)
        result.save(update_fields=["points"])


class Migration(migrations.Migration):
    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.AddField(
            model_name="testresult",
            name="score_percentage",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.RunPython(points_to_percentage, percentage_to_points),
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
