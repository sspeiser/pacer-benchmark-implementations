"""
Add identity attributes and a status to course runs.

All new fields start unset on pre-existing runs:
- semester, study_program, course_level, instructor are left empty on
  purpose - no value is fabricated or derived, so every pre-existing run
  shows up as "Needs review" until a person completes it through the
  edit form.
- status is the only field the migration fills in, as a pure function of
  the run's existing dates: Completed if the offering period has already
  ended, otherwise Active.

The data step only touches runs whose status is still unset, so re-running
it changes nothing.
"""


from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
from django.utils import timezone


def assign_run_status(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    today = timezone.localdate()

    # Offering period already ended -> Completed
    CourseRun.objects.filter(status__isnull=True, end_date__lt=today).update(
        status="completed"
    )
    # Still ongoing (or ending in the future) -> Active
    CourseRun.objects.filter(status__isnull=True).update(status="active")


def clear_run_status(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    CourseRun.objects.filter(status__in=["active", "completed"]).update(status=None)


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_score"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Semester of the run, e.g. 2026-WS (Demo runs may use any form)",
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
                help_text="Study program this run belongs to",
                max_length=20,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                help_text="Course level of this run",
                max_length=20,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                help_text="Instructor supervising this run",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="assigned_course_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                blank=True,
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                help_text="Active, Completed or Demo",
                max_length=20,
                null=True,
            ),
        ),
        migrations.RunPython(assign_run_status, clear_run_status),
    ]
