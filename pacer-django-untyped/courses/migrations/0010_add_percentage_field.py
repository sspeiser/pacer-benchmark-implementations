from django.db import migrations

class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0009_alter_testdate_registration_deadline'),  # Most recent migration before ours
    ]

    operations = [
        migrations.AddField(
            model_name='testresult',
            name='percentage',
            field=models.DecimalField(max_digits=6, decimal_places=2, null=True),
        ),
    ]


# We need to convert data after adding the column - use a custom script that runs on migration
