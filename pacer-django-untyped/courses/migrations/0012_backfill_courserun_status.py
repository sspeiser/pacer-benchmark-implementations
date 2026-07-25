from django.db import migrations
from django.utils import timezone


def set_status_from_dates(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    today = timezone.localdate()
    for course_run in CourseRun.objects.all():
        new_status = "completed" if course_run.end_date < today else "active"
        if course_run.status != new_status:
            course_run.status = new_status
            course_run.save(update_fields=["status"])


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0011_courserun_course_level_courserun_instructor_and_more'),
    ]

    operations = [
        migrations.RunPython(set_status_from_dates, noop),
    ]
