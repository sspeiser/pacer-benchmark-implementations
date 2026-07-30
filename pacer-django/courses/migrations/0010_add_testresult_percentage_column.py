# Step 1 of 2: Add the percentage column (nullable FloatField) so it exists on disk.
# The data migration (0011) will populate this column, then 0012 drops points.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(null=True, blank=True),
        ),
    ]
