from __future__ import annotations

from django.db import migrations


def assign_status_from_end_date(apps, schema_editor) -> None:
    """
    Bring pre-existing runs into the new shape without fabricating values.

    A run whose scheduled offering period has already ended becomes
    *Completed*; otherwise it stays *Active*. Identity attributes are left
    unset and are entered later through the edit form.
    """
    from django.utils import timezone

    CourseRun = apps.get_model("courses", "CourseRun")
    today = timezone.now().date()

    CourseRun.objects.filter(end_date__lt=today).update(status="completed")
    CourseRun.objects.filter(end_date__gte=today).update(status="active")


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0011_courserun_identity_fields"),
    ]

    operations = [
        migrations.RunPython(assign_status_from_end_date, migrations.RunPython.noop),
    ]
