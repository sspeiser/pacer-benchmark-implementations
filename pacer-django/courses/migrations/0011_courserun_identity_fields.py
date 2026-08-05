# Migration: Add identity fields to CourseRun (semester, study_program, course_level, instructor, status)

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def set_status_for_existing_runs(apps, schema_editor):
    """
    Set status for pre-existing runs: Completed if end_date has passed, Active otherwise.
    Leaves semester, study_program, course_level, and instructor unset (NULL).
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    from django.utils import timezone

    now = timezone.now()
    for run in CourseRun.objects.all():
        if run.end_date and run.end_date < now.date():
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_remove_testresult_points_testresult_percentage_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add identity fields (all nullable, so existing rows stay valid)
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
                help_text="Study program",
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
                help_text="Course level",
                max_length=10,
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
                help_text="Run status",
                max_length=20,
            ),
        ),
        # Set status for existing runs based on end_date
        migrations.RunPython(
            code=set_status_for_existing_runs,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
