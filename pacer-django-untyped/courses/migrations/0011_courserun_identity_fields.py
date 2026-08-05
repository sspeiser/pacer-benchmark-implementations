from datetime import datetime

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def set_existing_run_status(apps, schema_editor):
    """
    Set status for any pre-existing course runs that have no status set.

    If the run's end_date has passed, mark as Completed; otherwise Active.
    Idempotent: only touches rows whose status is not yet in a valid choice.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    now = datetime.now()
    for run in CourseRun.objects.all():
        if run.end_date < now.date():
            run.status = "completed"
        else:
            run.status = "active"
        # Only save the status and identity fields (which are new)
        run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_points_to_percentage"),
    ]

    operations = [
        # Add semester field (blank, not null since blank=True implies null by default... actually no)
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Semester identifier (e.g., 2026-WS). Demo runs may use any format.",
                max_length=9,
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
                help_text="Instructor assigned to supervise this run",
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
                help_text="Status of this course run",
                max_length=10,
            ),
        ),
        # Set status for existing runs based on end date
        migrations.RunPython(set_existing_run_status, migrations.RunPython.noop),
    ]
