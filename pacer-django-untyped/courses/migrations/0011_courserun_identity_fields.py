# Generated migration to add identity attributes to CourseRun


from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def set_status_for_existing_runs(apps, schema_editor):
    """Set status for existing runs: Completed if end_date is in the past, else Active."""
    from django.utils import timezone

    CourseRun = apps.get_model("courses", "CourseRun")
    now = timezone.now()
    for run in CourseRun.objects.all():
        if run.end_date < now.date():
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0010_testresult_percentage"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add identity fields with nullable defaults
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(
                blank=True,
                help_text="Semester identifier, e.g. 2026-WS",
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
                max_length=10,
            ),
        ),
        # Run data migration to set status based on end_date
        migrations.RunPython(set_status_for_existing_runs, migrations.RunPython.noop),
    ]
