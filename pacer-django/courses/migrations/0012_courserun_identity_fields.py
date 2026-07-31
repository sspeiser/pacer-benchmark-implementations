"""Add identity attributes and status to CourseRun model."""

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
from datetime import date


def set_existing_run_status(apps, schema_editor):
    """Set status: Completed if end_date passed, otherwise Active. Idempotent."""
    CourseRun = apps.get_model("courses", "CourseRun")
    today = date.today()
    for run in CourseRun.objects.filter(status=""):
        if run.end_date and run.end_date < today:
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("courses", "0011_alter_material_material_type"),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(blank=True, default="", help_text="e.g., 2026-WS or 2026-SS", max_length=20),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(blank=True, choices=[("BIF", "BIF"), ("BWI", "BWI")], default="", max_length=20),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(blank=True, choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")], default="", max_length=20),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(blank=True, help_text="Assigned instructor for this run", null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="supervised_course_runs", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(blank=True, choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")], default="", max_length=20),
        ),
        migrations.RunPython(set_existing_run_status, migrations.RunPython.noop),
    ]
