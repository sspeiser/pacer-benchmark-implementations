# Step 2 of 2: Drop the old 'points' column and finalize the percentage field.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0011_convert_points_to_percentage"),
    ]

    operations = [
        # Change percentage from temp definition to final one (with help_text)
        migrations.AlterField(
            model_name="testresult",
            name="percentage",
            field=models.FloatField(
                blank=True,
                help_text="Score as a percentage 0-100",
                null=True,
            ),
        ),
        # Drop the old points column entirely
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
