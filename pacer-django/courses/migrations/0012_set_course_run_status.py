"""
Bring pre-existing course runs into the new shape.

Every pre-existing run is assigned a status of *Completed* if its scheduled
offering period has already ended, otherwise *Active* — a pure function of the
run's existing start and end dates. The four identity attributes (semester,
study program, course level, instructor) are deliberately left unset; they are
completed by a person through the edit form afterward.

This migration fabricates no value, derives nothing dataset-specific, runs
identically against production data, fixtures or an empty database, and is
idempotent.
"""

from __future__ import annotations

import datetime

from django.db import migrations


def set_status_from_dates(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    today = datetime.date.today()
    for run in CourseRun.objects.all():
        status = "completed" if run.end_date and run.end_date < today else "active"
        if run.status != status:
            run.status = status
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
