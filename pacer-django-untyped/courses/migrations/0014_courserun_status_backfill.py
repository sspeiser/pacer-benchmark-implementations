"""Backfill course run status from the existing start/end dates.

A pure function of a run's dates: *Completed* if the offering period has
already ended, otherwise *Active*. The four identity attributes (semester,
study program, course level, instructor) are deliberately left unset — the
real values are entered through the in-application edit form, never by a
migration. No recorded result, registration, enrollment or participant is
touched. Idempotent: re-running produces exactly the same values.
"""

from django.db import migrations
from django.utils import timezone


def set_course_run_statuses(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    today = timezone.now().date()

    updated = []
    for run in CourseRun.objects.iterator():
        new_status = "completed" if run.end_date < today else "active"
        if run.status != new_status:
            run.status = new_status
            updated.append(run)

    if updated:
        CourseRun.objects.bulk_update(updated, ["status"], batch_size=500)


def unset_course_run_statuses(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    CourseRun.objects.filter(status__in=["active", "completed"]).update(
        status="active"
    )


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0013_courserun_course_level_courserun_instructor_and_more"),
    ]

    operations = [
        migrations.RunPython(
            set_course_run_statuses,
            reverse_code=unset_course_run_statuses,
        ),
    ]
