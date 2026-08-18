# Assign an initial status to every pre-existing course run: Completed if its
# scheduled offering period has already ended, otherwise Active. A pure
# function of the run's existing dates; the identity attributes are left
# unset (Needs review) for a person to complete through the edit form.
# Idempotent: re-running assigns the same status again.

from django.db import migrations
from django.utils import timezone


def assign_initial_status(apps, schema_editor):
    course_run = apps.get_model("courses", "CourseRun")
    today = timezone.now().date()
    course_run.objects.filter(end_date__lt=today).update(status="completed")
    course_run.objects.filter(end_date__gte=today).update(status="active")


def revert_initial_status(apps, schema_editor):
    course_run = apps.get_model("courses", "CourseRun")
    course_run.objects.update(status="active")


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0011_courserun_course_level_courserun_instructor_and_more'),
    ]

    operations = [
        migrations.RunPython(assign_initial_status, revert_initial_status),
    ]
