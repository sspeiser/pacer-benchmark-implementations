"""
Add identity fields to CourseRun and set initial status for existing runs.

Adds semester, study_program, course_level, instructor, and status fields.
Existing runs get their status derived from their end_date (Completed if past,
Active otherwise). Identity attributes are left unset so every pre-existing
run shows Needs review until edited through the UI.
"""

from datetime import date

from django.db import migrations, models
import django.db.models.deletion


def set_initial_status(apps, schema_editor):
    """Set status for existing runs based on whether their end_date has passed."""
    CourseRun = apps.get_model("courses", "CourseRun")
    today = date.today()

    # Runs whose end_date has already passed become Completed; others Active
    CourseRun.objects.filter(end_date__lt=today).update(status="completed")
    CourseRun.objects.filter(end_date__gte=today).update(status="active")


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0001_initial"),
        ("courses", "0010_testresult_percentage"),
    ]

    operations = [
        # Add identity fields
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True, default="", help_text="Semester identifier (e.g., 2026-WS)",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                default="",
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                default="",
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                help_text="Assigned instructor for this run",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="assigned_course_runs",
                to="accounts.user",
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                max_length=10,
            ),
        ),
        # Derive status from existing dates
        migrations.RunPython(set_initial_status, migrations.RunPython.noop),
    ]
