"""
Migration adding identity-bearing fields to CourseRun.

Adds: semester, study_program, course_level, instructor (FK), and status.
Sets status for existing runs based on whether their end_date has passed.
Leaves the four identity attributes unset (Needs review).
"""

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
from django.utils import timezone


def set_initial_status(apps, schema_editor):
    """Set status for existing CourseRun instances based on their end_date."""
    CourseRun = apps.get_model('courses', 'CourseRun')
    now = timezone.now()
    
    for run in CourseRun.objects.all():
        if run.end_date < now.date():
            run.status = 'completed'
        else:
            run.status = 'active'
        run.save(update_fields=['status'])


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_convert_points_to_percentage'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add new fields
        migrations.AddField(
            model_name='courserun',
            name='semester',
            field=models.CharField(
                blank=True,
                help_text='Semester in format YYYY-SS or YYYY-WS (e.g., 2026-WS)',
                max_length=9,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='study_program',
            field=models.CharField(
                blank=True,
                choices=[('BIF', 'BIF'), ('BWI', 'BWI')],
                help_text='Study program for this run',
                max_length=10,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='course_level',
            field=models.CharField(
                blank=True,
                choices=[('PRO-1', 'PRO-1'), ('PRO-2', 'PRO-2')],
                help_text='Course level for this run',
                max_length=10,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='instructor',
            field=models.ForeignKey(
                blank=True,
                help_text='Assigned instructor/supervisor for this run',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='assigned_course_runs',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='status',
            field=models.CharField(
                choices=[('active', 'Active'), ('completed', 'Completed'), ('demo', 'Demo')],
                default='active',
                help_text='Current status of the run',
                max_length=10,
            ),
        ),
        # Set initial status for existing runs
        migrations.RunPython(set_initial_status, elidable=True),
    ]
