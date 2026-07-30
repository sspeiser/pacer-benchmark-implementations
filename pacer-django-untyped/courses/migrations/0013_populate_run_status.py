# Data migration: assign status to existing course runs based on end_date.

from django.db import migrations
from django.utils import timezone


def set_existing_run_status(apps, schema_editor):
    today = timezone.localdate()
    CourseRun = apps.get_model("courses", "CourseRun")
    for run in CourseRun.objects.all():
        if run.end_date and run.end_date < today:
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0012_courserun_course_level_courserun_instructor_and_more"),
    ]

    operations = [
        migrations.RunPython(set_existing_run_status, migrations.RunPython.noop),
    ]
