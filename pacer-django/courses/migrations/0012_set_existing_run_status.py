# Data migration: set status on existing course runs based on dates

from django.db import migrations


def set_status_from_dates(app_state, _):
    """Set status to Completed if end_date has passed, Active otherwise."""
    CourseRun = app_state.get_model("courses", "CourseRun")
    from datetime import date
    today = date.today()
    for run in CourseRun.objects.all():
        # Only update if end_date is in the past and still active
        if run.end_date and run.status == "active" and run.end_date <= today:
            run.status = "completed"
            run.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0011_courserun_identity"),
    ]

    operations = [
        migrations.RunPython(set_status_from_dates, migrations.RunPython.noop),
    ]
