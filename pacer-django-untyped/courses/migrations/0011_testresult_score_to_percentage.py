from django.db import migrations


# One-time historical conversion: old unscaled points → percentage.
# Divisor is the scale for the test's position within its course.
DIVISORS_BY_TEST_NUMBER = {
    1: 60,
    2: 60,
    3: 30,
    4: 60,
    5: 60,
    6: 30,
}


def convert_points_to_percentage(apps, schema_editor):
    """
    Convert every existing test result from points to a percentage.

    - Results without a recorded score stay null.
    - Results whose test number has no known scale are left unconverted
      and printed for manual review.
    - Results that convert outside 0-100 are a data-quality problem: the
      formula is applied as written and the value stored as-is (never
      clamped), with a printed warning so it can be reviewed by hand.
    """
    TestResult = apps.get_model("courses", "TestResult")

    results = (
        TestResult.objects.filter(score__isnull=False)
        .select_related("test_registration__test")
        .order_by("pk")
    )

    for result in results:
        test = result.test_registration.test
        test_number = test.running_number
        points = result.score
        divisor = DIVISORS_BY_TEST_NUMBER.get(test_number)

        if divisor is None:
            print(
                f"WARNING: test result {result.pk} ({test.title}, test #{test_number}) "
                f"has no known scale; left unconverted at {points} — review by hand."
            )
            continue

        percentage = points / divisor * 100
        if percentage < 0 or percentage > 100:
            print(
                f"WARNING: test result {result.pk} ({test.title}, test #{test_number}) "
                f"converts to {percentage}, which is outside 0-100; stored as-is — review by hand."
            )
        result.score = percentage
        result.save(update_fields=["score"])


def noop(apps, schema_editor):
    # Reversing would require the original points values, which are gone.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_testresult_score'),
    ]

    operations = [
        migrations.RunPython(convert_points_to_percentage, noop),
    ]
