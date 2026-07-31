# Generated migration for course run identity attributes

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0013_add_participant_pace_level'),  # Use the latest existing migration
    ]

    operations = [
        migrations.AddField(
            model_name='courserun',
            name='semester',
            field=models.CharField(blank=True, help_text="Semester identifier like '2026-WS' or '2025-SS'", max_length=20),
        ),
        migrations.AddField(
            model_name='courserun',
            name='study_program',
            field=models.CharField(blank=True, choices=[('BIF', 'Bachelor of Informatics'), ('BWI', 'Bachelor of Web and Media Engineering')], help_text="Study program: BIF or BWI", max_length=10),
        ),
        migrations.AddField(
            model_name='courserun',
            name='course_level',
            field=models.CharField(blank=True, choices=[('PRO-1', 'Programming 1'), ('PRO-2', 'Programming 2')], help_text="Course level: PRO-1 or PRO-2", max_length=10),
        ),
        migrations.AddField(
            model_name='courserun',
            name='instructor',
            field=models.ForeignKey(blank=True, help_text="Assigned supervisor/instructor for this run (staff users and course instructors)", null=True, on_delete=models.SET_NULL, related_name='course_runs_instructor'),
        ),
        migrations.AddField(
            model_name='courserun',
            name='status',
            field=models.CharField(choices=[('active', 'Active'), ('completed', 'Completed'), ('demo', 'Demo')], default='active', max_length=15),
        ],
    ]
