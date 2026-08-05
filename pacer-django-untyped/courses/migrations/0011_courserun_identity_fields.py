"""
Add identity attributes and status to CourseRun.

Adds semester, study_program, course_level, instructor and status fields.
For existing runs: sets status based on end_date (Completed if past, Active otherwise),
leaves identity attributes unset (Needs review).
"""

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def assign_status_to_existing_runs(apps, schema_editor):
    """
    Assign status to pre-existing CourseRuns.
    Completed if end_date has passed, Active otherwise.
    Leaves identity attributes unset (Needs review).
    """
    from django.utils import timezone

    CourseRun = apps.get_model("courses", "CourseRun")
    now = timezone.now()

    for run in CourseRun.objects.all():
        if run.status is None or run.status == "":
            if run.end_date and run.end_date < now.date():
                run.status = "completed"
            else:
                run.status = "active"
            run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_points_to_percentage"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add identity attributes (all nullable, default None)
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Semester identifier, e.g. 2026-WS or 2026-SS",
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
                help_text="Current status of this run",
                max_length=10,
            ),
        ),
        # Assign status to existing runs based on end_date
        migrations.RunPython(
            assign_status_to_existing_runs,
            lambda apps, schema_editor: None,
        ),
    ]
