from django.conf import settings
from django.db import migrations, models
from django.utils import timezone


def set_existing_run_statuses(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    today = timezone.localdate()
    for course_run in CourseRun.objects.all():
        course_run.status = "completed" if course_run.end_date < today else "active"
        course_run.save(update_fields=["status"])


class Migration(migrations.Migration):
    dependencies = [("courses", "0010_testresult_percentage")]

    operations = [
        migrations.AddField(
            model_name="courserun",
            name="semester",
            field=models.CharField(blank=True, max_length=20, null=True),
        ),
        migrations.AddField(
            model_name="courserun",
            name="study_program",
            field=models.CharField(blank=True, max_length=20, null=True),
        ),
        migrations.AddField(
            model_name="courserun",
            name="course_level",
            field=models.CharField(blank=True, max_length=20, null=True),
        ),
        migrations.AddField(
            model_name="courserun",
            name="instructor",
            field=models.ForeignKey(blank=True, null=True, on_delete=models.SET_NULL, related_name="supervised_course_runs", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="courserun",
            name="status",
            field=models.CharField(choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")], default="active", max_length=20),
        ),
        migrations.RunPython(set_existing_run_statuses, migrations.RunPython.noop),
    ]
