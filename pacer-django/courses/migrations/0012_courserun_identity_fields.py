"""Add identity fields to CourseRun and populate status for existing data."""

from __future__ import annotations

from datetime import date

from django.db import migrations, models


def populate_status(apps: dict, schema_editor) -> None:  # noqa: ARG001
    """Set status for existing course runs based on end_date."""
    CourseRun = apps.get_model("courses", "CourseRun")
    today = date.today()
    for run in CourseRun.objects.all():
        if run.end_date < today:
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


def reverse_status(apps: dict, schema_editor) -> None:  # noqa: ARG001
    """Reverse is a no-op — identity fields start blank."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0011_alter_material_material_type"),
        ("accounts", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True, help_text="Semester identifier (e.g., 2026-WS)", max_length=10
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
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                help_text="Assigned instructor/supervisor for this run",
                null=True,
                on_delete=models.deletion.SET_NULL,
                related_name="supervised_course_runs",
                to="accounts.user",
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                help_text="Status of this course run",
                max_length=10,
            ),
        ),
        migrations.RunPython(populate_status, reverse_status),
    ]
