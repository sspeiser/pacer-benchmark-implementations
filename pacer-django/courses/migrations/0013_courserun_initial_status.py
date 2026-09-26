# Assigns an initial status to pre-existing course runs.

# A run whose scheduled offering period has already ended (end date in the
# past) becomes Completed; otherwise Active. Identity attributes (semester,
# study program, course level, instructor) are deliberately left unset.

from django.db import migrations
from django.utils import timezone


def assign_statuses(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    today = timezone.now().date()
    for run in CourseRun.objects.all():
        expected = "completed" if (run.end_date and run.end_date < today) else "active"
        if run.status != expected:
            CourseRun.objects.filter(pk=run.pk).update(status=expected)


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0012_courserun_course_level_courserun_instructor_and_more'),
    ]

    operations = [
        migrations.RunPython(assign_statuses, noop),
    ]
