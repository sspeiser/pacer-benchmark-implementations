from __future__ import annotations

from datetime import date

from django.db import migrations


def set_status_from_dates(apps, schema_editor):
    """
    Bring pre-existing runs into the new shape.

    Status is a pure function of the run's existing start/end dates: a run
    whose scheduled offering period has already ended is Completed, otherwise
    Active. The four identity attributes are left unset (Needs review).

    Idempotent: recomputes purely from the run's dates, so re-running changes
    nothing observable.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    today = date.today()
    for run in CourseRun.objects.all():
        new_status = "completed" if run.end_date < today else "active"
        if run.status != new_status:
            run.status = new_status
            run.save(update_fields=["status"])


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0011_courserun_course_level_courserun_instructor_and_more"),
    ]

    operations = [
        migrations.RunPython(set_status_from_dates, noop),
    ]
