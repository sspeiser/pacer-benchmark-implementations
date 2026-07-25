import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.utils import timezone


def set_initial_status(apps, schema_editor):
    # A pre-existing run whose scheduled offering period has already ended is
    # Completed; every other pre-existing run is Active. This is a pure function
    # of the run's start/end dates, so it is idempotent and dataset-independent.
    CourseRun = apps.get_model("courses", "CourseRun")
    today = timezone.now().date()
    for run in CourseRun.objects.all():
        run.status = "completed" if run.end_date < today else "active"
        run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("courses", "0010_testresult_points_to_percentage"),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text='e.g., "2026-WS" or "2026-SS"',
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                max_length=20,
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
                related_name="supervised_course_runs",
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
                max_length=20,
            ),
        ),
        migrations.RunPython(set_initial_status, migrations.RunPython.noop),
    ]
