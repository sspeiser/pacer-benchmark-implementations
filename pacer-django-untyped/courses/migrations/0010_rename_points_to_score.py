# Generated migration to rename TestResult.points -> score

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        (
            "courses",
            "0009_alter_testdate_registration_deadline",
        ),
    ]

    operations = [
        migrations.RenameField(
            model_name="testresult",
            old_name="points",
            new_name="score",
        ),
    ]
