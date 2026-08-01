# Migration to add percentage field alongside existing points field
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
    ]

    operations = [
        # Add new percentage field (Decimal for fractional percentages)
        migrations.AddField(
            model_name='testresult',
            name='percentage',
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text="Percentage score on a scale of 0-100",
                max_digits=5,
                null=True,
                verbose_name="Percentage (0-100)",
            ),
        ),
    ]
