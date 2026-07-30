"""
Convert existing TestResult.points (unscaled integer) to score (percentage 0-100).

Test number divisors:
    Tests 1, 2, 4, 5 → divisor 60
    Tests 3, 6       → divisor 30
"""

from decimal import Decimal

from django.db import migrations


TEST_DIVISORS = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}


def convert_points_to_score(app_config, _old_state):
    TestResult = app_config.get_model("courses", "TestResult")
    warnings = []

    for result in TestResult.objects.all():
        if result.score is not None:
            continue  # already has a score (idempotent)
        if result.points is None:
            continue  # no points recorded either, nothing to convert

        registration = result.test_registration
        test_number = registration.test.running_number
        divisor = TEST_DIVISORS.get(test_number)

        if divisor is None:
            warnings.append(
                f"TestResult {result.pk}: test {registration.test.title} "
                f"(running_number={test_number}) has no known scale — leaving points={result.points} unchanged"
            )
            continue

        result.score = Decimal(result.points) / Decimal(divisor) * Decimal(100)
        result.save(update_fields=["score"])

    if warnings:
        print("Unmigrated test results (no known scale):")
        for w in warnings:
            print(f"  {w}")


def reverse_score_to_points(app_config, _old_state):
    TestResult = app_config.get_model("courses", "TestResult")

    for result in TestResult.objects.filter(score__isnull=False).exclude(points__isnull=False):
        if result.points is not None:
            continue  # original points survived, nothing to reverse

        registration = result.test_registration
        test_number = registration.test.running_number
        divisor = TEST_DIVISORS.get(test_number)

        if divisor is None:
            continue  # cannot reverse without knowing the divisor

        result.points = int(round(float(result.score) / Decimal(100) * divisor))
        result.save(update_fields=["points"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_add_testresult_score_field"),
    ]

    operations = [
        migrations.RunPython(convert_points_to_score, reverse_score_to_points),
    ]
