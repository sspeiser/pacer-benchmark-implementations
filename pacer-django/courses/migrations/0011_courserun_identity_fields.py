# Migration: Add identity-bearing fields to CourseRun

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def set_status_for_existing_runs(apps, schema_editor):
    """
    Set status for pre-existing runs based on whether their end_date has passed.
    - Completed if end_date < today (at migration time)
    - Active otherwise
    Identity attributes remain unset (NULL).
    """
    from django.utils import timezone
    
    CourseRun = apps.get_model('courses', 'CourseRun')
    now = timezone.now().date()
    
    for run in CourseRun.objects.all():
        if not run._state.adding:  # Only existing rows, not in-memory new ones
            if run.end_date < now:
                run.status = 'completed'
            else:
                run.status = 'active'
            # Do NOT set semester, study_program, course_level, or instructor
            # They should remain NULL / unset after migration
            run.save(update_fields=['status'])


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_convert_points_to_percentage'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add new fields to CourseRun model
        migrations.AddField(
            model_name='courserun',
            name='semester',
            field=models.CharField(
                blank=True,
                max_length=20,
                null=True,
                help_text='Semester code (e.g., 2026-WS). Format: YYYY-SS or YYYY-WS'
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='study_program',
            field=models.CharField(
                blank=True,
                max_length=10,
                null=True,
                choices=[('BIF', 'BIF'), ('BWI', 'BWI')],
                help_text='Study program code'
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='course_level',
            field=models.CharField(
                blank=True,
                max_length=10,
                null=True,
                choices=[('PRO-1', 'PRO-1'), ('PRO-2', 'PRO-2')],
                help_text='Course level code'
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='instructor',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                to=settings.AUTH_USER_MODEL,
                help_text='Assigned instructor for this run',
                related_name='assigned_course_runs'
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='status',
            field=models.CharField(
                default='active',
                max_length=10,
                choices=[('active', 'Active'), ('completed', 'Completed'), ('demo', 'Demo')],
                help_text='Current status of the course run'
            ),
        ),
        # Run data migration to set status on existing rows
        migrations.RunPython(
            set_status_for_existing_runs,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
