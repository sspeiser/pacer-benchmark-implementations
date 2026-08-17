import django.db.models as models
from django.db import migrations


class Migration(migrations.Migration):

    initial = False

    dependencies = [
        ("courses", "0009_alter_testdate_registration_deadline"),
    ]

    operations = [
        migrations.AddField(
            model_name="testresult",
            name="percentage",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text="Score as a percentage (0-100)",
                max_digits=6,
                null=True,
            ),
        ),
    ]
