# Migration: Add identity-bearing attributes to CourseRun

import django.db.models
from django.db import migrations, models


def _set_run_status(apps, schema_editor):
    """Set status based on whether the run's end_date has passed."""
    from datetime import datetime
    from datetime import time as dt_time
    
    CourseRun = apps.get_model("courses", "CourseRun")
    from django.utils import timezone

    now = timezone.now()
    for run in CourseRun.objects.all():
        # Compare: end_date (DateField) vs now (datetime)
        # end of day on the end_date is when the run ends
        end_dt = datetime.combine(run.end_date, dt_time(23, 59, 59))
        if timezone.is_naive(end_dt):
            end_dt = timezone.make_aware(end_dt)
        if end_dt < now:
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


def _noop(apps, schema_editor):
    """No-op for reverse."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_remove_testresult_points_testresult_percentage_and_more"),
        ("accounts", "0001_initial"),
    ]

    operations = [
        # Add semester field
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                default="",
                help_text="e.g. 2026-WS, 2026-SS (four-digit year, hyphen SS or WS)",
                max_length=20,
            ),
        ),
        # Add study_program field
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                default="",
                help_text="Study program identifier",
                max_length=10,
            ),
        ),
        # Add course_level field
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                default="",
                help_text="Course level identifier",
                max_length=10,
            ),
        ),
        # Add instructor field (nullable FK)
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                help_text="Assigned instructor/supervisor for this run",
                null=True,
                on_delete=django.db.models.SET_NULL,
                related_name="taught_runs",
                to="accounts.user",
            ),
        ),
        # Add status field
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[
                    ("active", "Active"),
                    ("completed", "Completed"),
                    ("demo", "Demo"),
                ],
                default="active",
                help_text="Run status (Active, Completed, Demo)",
                max_length=10,
            ),
        ),
        # Set status for existing runs: completed if end_date in the past, active otherwise
        migrations.RunPython(
            code=_set_run_status,
            reverse_code=_noop,
        ),
    ]
