from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),
    ]

    operations = [
        migrations.AddField(
            model_name='testresult',
            name='percentage',
            field=models.FloatField(blank=True, help_text='Score as a percentage (0-100)', null=True),
        ),
    ]
