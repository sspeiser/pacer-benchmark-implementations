# Generated for the points -> percentage change.

from decimal import ROUND_HALF_UP, Decimal

from django.db import migrations, models

# Historical grading scale per test number (position within the course):
# tests 1, 2, 4, 5 were out of 60; tests 3, 6 out of 30.
SCORE_SCALES = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_score(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    results = (
        TestResult.objects.select_related("test_registration__test").order_by("id")
    )
    converted = []
    unknown_scale = []
    out_of_range = []
    for result in results:
        points = result.points
        if points is None:
            continue
        running_number = result.test_registration.test.running_number
        divisor = SCORE_SCALES.get(running_number)
        if divisor is None:
            unknown_scale.append(result)
            continue
        score = ((Decimal(points) * 100) / Decimal(divisor)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        result.score = score
        converted.append(result)
        if not (Decimal(0) <= score <= Decimal(100)):
            out_of_range.append(result)

    TestResult.objects.bulk_update(converted, ["score"])

    if unknown_scale:
        rows = ", ".join(
            f"test_result id={r.id} (test #{r.test_registration.test.running_number}, "
            f"points={r.points})"
            for r in unknown_scale
        )
        print(
            "WARNING: points->score conversion left unconverted test results with a "
            f"test number outside 1-6 (no known scale) — review by hand: {rows}"
        )
    if out_of_range:
        rows = ", ".join(
            f"test_result id={r.id} (test #{r.test_registration.test.running_number}, "
            f"score={r.score})"
            for r in out_of_range
        )
        print(
            "WARNING: converted scores outside 0-100 were stored as-is (the original "
            f"points were not on the claimed scale) — review by hand: {rows}"
        )


def revert_score_to_points(apps, schema_editor):
    TestResult = apps.get_model("courses", "TestResult")
    results = (
        TestResult.objects.select_related("test_registration__test").order_by("id")
    )
    converted = []
    for result in results:
        score = result.score
        if score is None:
            continue
        divisor = SCORE_SCALES.get(result.test_registration.test.running_number)
        if divisor is None:
            continue
        points = (score * Decimal(divisor) / 100).to_integral_value(
            rounding="ROUND_HALF_UP"
        )
        result.points = int(points)
        converted.append(result)

    TestResult.objects.bulk_update(converted, ["points"])


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
    ]

    operations = [
        migrations.AddField(
            model_name='testresult',
            name='score',
            field=models.DecimalField(blank=True, decimal_places=2, help_text='Test result as a percentage (0-100)', max_digits=8, null=True),
        ),
        migrations.RunPython(convert_points_to_score, revert_score_to_points),
        migrations.RemoveField(
            model_name='testresult',
            name='points',
        ),
    ]
