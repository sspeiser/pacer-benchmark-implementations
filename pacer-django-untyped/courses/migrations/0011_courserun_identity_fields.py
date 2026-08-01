"""
Add identity attributes and status to CourseRun.

Every pre-existing run gets a status derived from its dates
(Completed if end_date has passed, Active otherwise).
The four identity attributes (semester, study program, course level,
instructor) are added as nullable and left unset for existing data."""


from django.conf import settings
from django.db import migrations, models
from django.utils import timezone


def set_status_for_existing_runs(apps, schema_editor):
    """Assign Active or Completed to every existing run based on dates."""
    CourseRun = apps.get_model("courses", "CourseRun")
    now_date = timezone.now().date()

    for run in CourseRun.objects.all():
        if run.end_date < now_date:
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_percentage"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Semester identifier (e.g., 2026-WS)",
                max_length=9,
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
                on_delete=models.SET_NULL,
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
                max_length=10,
            ),
        ),
        migrations.RunPython(
            set_status_for_existing_runs,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
