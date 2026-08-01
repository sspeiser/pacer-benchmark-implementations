# Add identity attributes and status to CourseRun.
# Data migration: set status based on end_date; leave identity attributes blank.

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def set_existing_run_status(apps, schema_editor):
    """
    Set status for pre-existing runs:
    - Completed if the run's end_date has already passed
    - Active otherwise
    Identity attributes (semester, study_program, course_level, instructor)
    are left unset — they will be filled through the edit form.
    """
    from django.utils import timezone

    CourseRun = apps.get_model("courses", "CourseRun")
    today = timezone.now().date()

    for run in CourseRun.objects.all():
        if run.end_date < today:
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
        # Add identity attribute fields (all nullable, no defaults)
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
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="taught_course_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        # Add status field with default (so existing rows get a value)
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                max_length=10,
            ),
        ),
        # Data migration: correct status based on actual end_date
        migrations.RunPython(set_existing_run_status, migrations.RunPython.noop),
    ]
