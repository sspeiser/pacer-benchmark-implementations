"""
Add identity attributes and status to CourseRun.

This migration introduces:
- semester: text field for semester identifier (e.g., 2026-WS)
- study_program: text field with choices (BIF, BWI)
- course_level: text field with choices (PRO-1, PRO-2)
- instructor: FK to User for assigned instructor
- status: text field with choices (active, completed, demo)

For pre-existing runs:
- Status is set based on end_date: Completed if end_date has passed, Active otherwise
- Identity attributes are left unset (None/blank)

The migration is idempotent - running it again changes nothing observable.
It does not alter any recorded results, registrations, enrollments or participants.
"""

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def set_status_for_existing_runs(apps, schema_editor):
    """
    Set status for existing CourseRun instances based on end_date.

    Runs whose scheduled offering period has already ended get 'completed' status.
    Runs still ongoing or in the future get 'active' status.
    """
    from django.utils import timezone
    
    CourseRun = apps.get_model('courses', 'CourseRun')
    now = timezone.now()
    
    # Set completed for runs that have ended but still have active status
    # This is idempotent - only changes runs that need it
    CourseRun.objects.filter(end_date__lt=now.date(), status='active').update(status='completed')


def reverse_status(apps, schema_editor):
    """Reverse is a no-op - we can't know the original state."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_testresult_score_rename_points'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add new fields with null/blank defaults for existing data
        migrations.AddField(
            model_name='courserun',
            name='semester',
            field=models.CharField(
                blank=True,
                help_text='Semester identifier, e.g., 2026-WS',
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
                help_text='Study program (BIF, BWI)',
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
                help_text='Course level (PRO-1, PRO-2)',
                max_length=10,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='instructor',
            field=models.ForeignKey(
                blank=True,
                help_text='Assigned instructor for this run',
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
                help_text='Run status: Active, Completed, or Demo',
                max_length=20,
            ),
        ),
        # Set correct status for existing runs based on end_date
        migrations.RunPython(set_status_for_existing_runs, reverse_status),
    ]
