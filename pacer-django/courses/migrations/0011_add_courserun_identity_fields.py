# Add identity fields to CourseRun: semester, study_program, course_level, instructor, status.
# Sets status based on whether the run's end_date has passed.

from __future__ import annotations

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.utils import timezone


def set_initial_status(apps, schema_editor):
    """Set status for pre-existing runs: Completed if end_date is in the past, Active otherwise."""
    CourseRun = apps.get_model("courses", "CourseRun")
    now = timezone.now()
    course_runs_past = CourseRun.objects.filter(end_date__lt=now.date())
    course_runs_past.update(status="completed")
    # Runs whose end date is in the future get 'active' (already set as default)


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_convert_points_to_percentage'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add identity fields — nullable, no values fabricated
        migrations.AddField(
            model_name='courserun',
            name='semester',
            field=models.CharField(
                blank=True,
                help_text='Semester identifier, e.g. 2026-WS',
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
                max_length=10,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='instructor',
            field=models.ForeignKey(
                blank=True,
                help_text='Instructor assigned to supervise this run',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='assigned_course_runs',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        # Status added with default 'active' — existing future runs get Active
        migrations.AddField(
            model_name='courserun',
            name='status',
            field=models.CharField(
                choices=[
                    ('active', 'Active'),
                    ('completed', 'Completed'),
                    ('demo', 'Demo'),
                ],
                default='active',
                max_length=10,
            ),
        ),
        # Then reclassify past runs as Completed
        migrations.RunPython(
            set_initial_status,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
