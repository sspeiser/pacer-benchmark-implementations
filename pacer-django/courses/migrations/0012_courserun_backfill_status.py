"""Backfill course run status from the offering period.

Every pre-existing run gets a status of 'completed' if its scheduled
offering period has already ended, otherwise 'active'. A pure function of
each run's existing start/end dates. The four identity attributes
(semester, study program, course level, instructor) are deliberately left
unset and completed later through the in-application edit form.
Idempotent: re-applying the same rule changes nothing.
"""

from django.db import migrations
from django.utils import timezone


def backfill_status(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    today = timezone.now().date()
    for run in CourseRun.objects.all():
        new_status = "completed" if run.end_date < today else "active"
        if run.status != new_status:
            run.status = new_status
            run.save(update_fields=["status"])


def no_op(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0011_courserun_course_level_courserun_instructor_and_more'),
    ]

    operations = [
        migrations.RunPython(backfill_status, no_op),
    ]
