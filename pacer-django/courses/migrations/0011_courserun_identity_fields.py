from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


def assign_run_statuses(apps, schema_editor):
    """
    Bring pre-existing runs into the new shape.

    Runs whose offering period has already ended get status Completed,
    all others get Active. This is a pure function of each run's existing
    start/end dates and the migration date; it fabricates no identity
    values and touches no enrollments, registrations or results.

    Running it again changes nothing: runs already set to Completed (or
    any status) by an earlier pass are not modified, and the Active ->
    Completed flip for ended runs is itself idempotent.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    today = django.utils.timezone.now().date()
    CourseRun.objects.filter(status="active", end_date__lt=today).update(
        status="completed"
    )


def reset_run_statuses(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    CourseRun.objects.filter(status="completed").update(status="active")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_points_to_percentage"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Semester in the form 2026-WS or 2026-SS (e.g., 2026-WS)",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                default="",
                help_text="Study program this run belongs to",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                default="",
                help_text="Course level this run targets",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                help_text="Assigned instructor supervising this run",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="supervised_course_runs",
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
                max_length=20,
            ),
        ),
        migrations.RunPython(assign_run_statuses, reset_run_statuses),
    ]
