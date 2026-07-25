from django.db import migrations
from django.utils import timezone


def set_status_from_dates(apps, schema_editor):
    """Bring pre-existing runs into the new shape.

    A run whose scheduled offering period has already ended (its end date is in
    the past) is Completed; otherwise it is Active. The four identity attributes
    (semester, study program, course level, instructor) are deliberately left
    unset so each pre-existing run surfaces as "Needs review" until a person
    completes them through the edit form. Nothing else is touched.
    """
    CourseRun = apps.get_model("courses", "CourseRun")
    today = timezone.now().date()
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
