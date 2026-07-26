"""Add identity fields and status to CourseRun."""

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def set_existing_status(apps, schema_editor):
    """
    Set status for pre-existing runs: Completed if end_date in the past, Active otherwise.
    Leaves identity attributes unset (NULL).
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    from django.utils import timezone
    now = timezone.now().date()
    for run in CourseRun.objects.all():
        if run.end_date < now:
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_remove_testresult_points_testresult_score_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add identity attributes (all nullable, no default - pre-existing data stays NULL)
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Semester identifier, e.g. 2026-WS",
                max_length=50,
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
        # Add status with default "active" so ADDITION OF COLUMN works
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                max_length=10,
            ),
        ),
        # Now fix pre-existing runs: set status based on end_date
        migrations.RunPython(set_existing_status, migrations.RunPython.noop),
    ]
