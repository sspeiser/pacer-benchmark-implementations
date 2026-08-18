from django.db import migrations
from django.utils import timezone


def set_status_from_dates(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    today = timezone.localdate()
    CourseRun.objects.filter(end_date__lt=today).update(status="completed")
    CourseRun.objects.filter(end_date__gte=today).update(status="active")


def reset_status(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    CourseRun.objects.update(status="active")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0013_courserun_identity_fields"),
    ]

    operations = [
        migrations.RunPython(set_status_from_dates, reset_status),
    ]
