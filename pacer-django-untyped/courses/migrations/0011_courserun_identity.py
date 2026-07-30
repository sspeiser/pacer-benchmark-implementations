# Generated migration for CourseRun identity fields

from datetime import date

from django.conf import settings
from django.db import migrations, models


def set_existing_runs_status(apps, _schema_editor):
    """Set status on existing runs: Completed if past end_date, else Active."""
    CourseRun = apps.get_model("courses", "CourseRun")
    today = date.today()

    for run in CourseRun.objects.all().iterator():
        if run.end_date is not None and run.end_date < today:
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


def reverse_set_status(apps, _schema_editor):
    """Reset status to default Active for all runs."""
    CourseRun = apps.get_model("courses", "CourseRun")
    CourseRun.objects.update(status="active")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_score"),
    ]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(blank=True, default="", max_length=100),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(
                blank=True,
                choices=[("BIF", "BIF"), ("BWI", "BWI")],
                default="",
                max_length=20,
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(
                choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")],
                default="active",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(
                blank=True,
                choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")],
                default="",
                max_length=20,
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=models.SET_NULL,
                related_name="instructor_runs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.RunPython(set_existing_runs_status, reverse_set_status),
    ]
