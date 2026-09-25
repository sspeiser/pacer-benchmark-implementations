"""
Migration to add identity attributes and status to CourseRun.

Adds semester, study_program, course_level, instructor, and status fields.
Sets status for pre-existing runs based on their end dates (Completed if past, Active otherwise).
Leaves identity attributes unset (NULL) so they show as Needs review.
"""

from django.db import migrations, models
from django.conf import settings
import django.db.models


def set_initial_status(apps, schema_editor):
    """
    Set status for pre-existing course runs based on their end dates.
    Runs whose end_date is in the past get Completed, others get Active.
    Identity attributes remain unset (NULL).
    """
    from django.utils import timezone
    
    CourseRun = apps.get_model('courses', 'CourseRun')
    now = timezone.now()
    
    for run in CourseRun.objects.all():
        # Only set status if not already set (idempotent)
        if run.status is None or run.status == '':
            if run.end_date and run.end_date < now.date():
                run.status = 'completed'
            else:
                run.status = 'active'
            run.save(update_fields=['status'])


def reverse_set_initial_status(apps, schema_editor):
    """No-op reverse - we don't need to undo status setting."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_remove_testresult_points_testresult_percentage_and_more'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add status field with default NULL initially, then data migration sets it
        migrations.AddField(
            model_name='courserun',
            name='semester',
            field=models.CharField(
                blank=True,
                help_text='e.g. 2026-SS or 2026-WS',
                max_length=20,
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
                on_delete=django.db.models.SET_NULL,
                related_name='taught_course_runs',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='status',
            field=models.CharField(
                blank=True,
                choices=[('active', 'Active'), ('completed', 'Completed'), ('demo', 'Demo')],
                default='',
                help_text='Current status of this course run',
                max_length=10,
            ),
        ),
        # Data migration to set initial status based on end dates
        migrations.RunPython(
            set_initial_status,
            reverse_code=reverse_set_initial_status,
        ),
        # Now make status non-blank with a proper default for new records
        migrations.AlterField(
            model_name='courserun',
            name='status',
            field=models.CharField(
                choices=[('active', 'Active'), ('completed', 'Completed'), ('demo', 'Demo')],
                default='active',
                help_text='Current status of this course run',
                max_length=10,
            ),
        ),
    ]
