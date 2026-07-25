from django.db import migrations
from django.utils import timezone


def set_status_from_dates(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    today = timezone.localdate()

    # New CourseRun rows already default to "active" (set by the preceding
    # AddField migration). Only runs whose offering period has already ended
    # need to be flipped to "completed"; everything else is correctly active.
    CourseRun.objects.filter(end_date__lt=today).update(status="completed")


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0011_courserun_identity_and_status"),
    ]

    operations = [
        migrations.RunPython(set_status_from_dates, noop_reverse),
    ]
