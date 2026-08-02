# Generated migration for multi-run enrollment features

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0011_courserun_identity'),  # Adjust to match last existing migration
    ]

    operations = [
        migrations.AddField(
            model_name='courseuser',
            name='is_demo_run_user',
            field=models.BooleanField(default=False, help_text='User belongs to a Demo run enrollment - excluded from all real-run aggregates'),
        ),
        migrations.AddField(
            model_name='courseuser',
            name='is_staff_role',
            field=models.BooleanField(default=False, help_text='User has staff role - excluded from progress calculations for non-staff runs'),
        ),
    ]
