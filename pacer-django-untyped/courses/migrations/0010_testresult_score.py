# Generated migration: rename TestResult.points to score (DecimalField for percentages)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.AddField(
            model_name="testresult",
            name="score",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text="Score as a percentage (0-100)",
                max_digits=5,
                null=True,
            ),
        ),
    ]
