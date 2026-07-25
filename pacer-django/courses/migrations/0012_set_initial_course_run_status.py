from __future__ import annotations

from datetime import date
from typing import Any

from django.apps import registry
from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor


def set_initial_status(apps: registry.Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """
    Assign a status to every pre-existing course run based on its dates.

    Completed if the run's end date has already passed, otherwise Active.
    Leaves the identity attributes (semester, study program, course level,
    instructor) untouched — they start unset (Needs review) and are filled
    in later through the edit form.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    today = date.today()

    for course_run in CourseRun.objects.all():
        new_status = "completed" if course_run.end_date < today else "active"
        if course_run.status != new_status:
            course_run.status = new_status
            course_run.save(update_fields=["status"])


def noop(apps: registry.Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    pass


class Migration(migrations.Migration):

    dependencies: list[Any] = [
        ("courses", "0011_add_course_run_identity"),
    ]

    operations = [
        migrations.RunPython(set_initial_status, noop),
    ]
