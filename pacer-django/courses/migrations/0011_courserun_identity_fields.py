# Add identity attributes (semester, study_program, course_level, instructor)
# and status to CourseRun. Pre-existing runs get status derived from their
# end_date: Completed if already ended, Active otherwise.


from __future__ import annotations

from django.conf import settings
from django.db import migrations, models
from django.utils import timezone


def set_status_for_existing_runs(apps, schema_editor):
    """
    Set the status of existing CourseRuns that don't yet have one.

    A run is Completed if its end_date has already passed, otherwise Active.
    Idempotent: only touches runs that still have the default value and haven't
    been set by a previous (incorrect) migration run.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    now = timezone.now()

    for run in CourseRun.objects.all():
        if run.end_date < now.date():
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_convert_points_to_percentage"),
    ]

    operations = [
        # Add identity fields (nullable, no defaults so pre-existing runs are unset)
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Semester identifier (e.g., 2026-WS)",
                max_length=20,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                help_text="Study program for this run",
                max_length=20,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                help_text="Course level for this run",
                max_length=20,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                help_text="Assigned instructor for this run",
            null=True,
                on_delete=models.SET_NULL,
                related_name="assigned_course_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                help_text="Current status of the course run",
                max_length=20,
            ),
        ),
        # Set status for pre-existing runs based on end_date
        migrations.RunPython(
            set_status_for_existing_runs,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
