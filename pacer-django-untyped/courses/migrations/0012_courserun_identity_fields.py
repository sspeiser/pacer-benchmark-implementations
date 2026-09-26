# Migration to add identity fields to CourseRun model.
# Adds semester, study_program, course_level, instructor, and status fields.
# Sets status based on existing start/end dates.

import django.utils.timezone
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def set_initial_status(apps, schema_editor):
    """
    Set status for existing course runs:
    - Completed if end_date has passed
    - Active otherwise
    
    Leaves identity attributes (semester, study_program, course_level, instructor) null.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    now = django.utils.timezone.now().date()

    for run in CourseRun.objects.all():
        if run.end_date < now:
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0011_convert_points_to_percentages"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add new fields with null=True, blank=True for idempotency
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="e.g., 2026-WS or 2026-SS",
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
                max_length=10,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                max_length=10,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                help_text="Assigned instructor/ supervisor for this run",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="taught_course_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                max_length=20,
            ),
        ),
        # Set status for existing runs based on dates
        migrations.RunPython(
            set_initial_status,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
