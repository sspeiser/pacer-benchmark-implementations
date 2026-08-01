
# One-time conversion: historical IntegerPoints -> Decimal score (percentage 0-100)


from django.db import migrations, models


def convert_app(apps, schema_editor):
    """Convert test result points to percentage scores at startup.

    Tests 1-2 and 4-5 use divisor=60 -> points/60*100 = percent
    Test 3 uses smaller scale divisor=30"""
