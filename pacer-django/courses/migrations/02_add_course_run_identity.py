# Migration for adding identity-bearing fields to CourseRun

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_testresult_percentage'),  # Latest existing migration before this one
    ]

    operations = [
        migrations.AddField(
            model_name='courserun',
            name='semester',
            field=models.CharField(blank=True, help_text="Semester identifier in format YYYY-SS or YYYY-Ws (e.g. '2026-WS')", max_length=20),
        ),
        migrations.AddField(
            model_name='courserun',
            name='study_program',
            field=models.CharField(blank=True, help_text="Study program identifier (e.g., 'BIF', 'BWI')", max_length=10),
        ),
    ]
