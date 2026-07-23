# Generated manually
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
    ]

    operations = [
        migrations.AddField(
            model_name='testresult',
            name='percentage',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True),
        ),
    ]
