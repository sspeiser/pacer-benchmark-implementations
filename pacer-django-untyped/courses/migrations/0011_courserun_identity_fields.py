"""
Add identity fields to CourseRun: semester, study_program, course_level,
instructor, and status.

For existing runs:
  - Set status based on dates: Completed if end_date has passed, else Active
  - Leave identity attributes unset (NULL/blank) — they show as Needs review
"""

from datetime import datetime

from django.conf import settings
from django.db import migrations, models
from django.utils import timezone
import django.db.models.deletion


def set_status_for_existing_runs(apps, schema_editor):
    """
    Set status for existing runs: Completed if end_date has passed, else Active.
    """
    CourseRun = apps.get_model('courses', 'CourseRun')
    now = timezone.now().date()
    
    completed_runs = CourseRun.objects.filter(end_date__lt=now)
    completed_runs.update(status='completed')
    
    active_runs = CourseRun.objects.filter(end_date__gte=now, status='active')
    # These are already 'active' by default, so no change needed
    # But for runs that haven't been set yet:
    unset_statuses = CourseRun.objects.filter(status='active', end_date__gte=now)
    # Already active by default, nothing to do


def reverse_status(apps, schema_editor):
    """
    Reverse: reset all statuses to default (active).
    """
    CourseRun = apps.get_model('courses', 'CourseRun')
    CourseRun.objects.update(status='active')


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_testresult_score_rename_points'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add identity fields with null/blank allowed
        migrations.AddField(
            model_name='courserun',
            name='semester',
            field=models.CharField(
                blank=True,
                help_text='Semester identifier, e.g. 2026-WS or 2026-SS',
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
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='instructed_runs',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='status',
            field=models.CharField(
                choices=[('active', 'Active'), ('completed', 'Completed'), ('demo', 'Demo')],
                default='active',
                help_text='Status of this course run',
                max_length=10,
            ),
        ),
        # Data migration: set status based on dates
        migrations.RunPython(set_status_for_existing_runs, reverse_status),
    ]
