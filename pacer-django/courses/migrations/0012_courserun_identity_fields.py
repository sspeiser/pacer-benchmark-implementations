# Migration 0012: Add identity fields to CourseRun.
#
# Adds semester, study_program, course_level, instructor, and status fields.
# Sets status for existing runs based on their end_date.
# Leaves the four identity attributes unset (None) — they will be populated
# through the UI after migration.

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def set_existing_run_status(apps, schema_editor):
    """
    Set status for existing runs: Completed if end_date has passed, otherwise Active.
    Leaves identity attributes unset (None).
    """
    from django.utils import timezone

    CourseRun = apps.get_model("courses", "CourseRun")
    now = timezone.now().date()

    for run in CourseRun.objects.all():
        if run.end_date and run.end_date < now:
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0011_alter_material_material_type_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add identity fields (all nullable)
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="e.g., 2026-WS or 2026-SS",
                max_length=10,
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
                help_text="Course level for this run",
                max_length=10,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                help_text="Assigned instructor/supervisor for this run",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="taught_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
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
                help_text="Run status",
                max_length=10,
            ),
        ),
        # Set status for existing runs based on end_date
        migrations.RunPython(
            set_existing_run_status,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
