# Generated migration to set course run status based on end_date

from django.db import migrations
from django.utils import timezone


def set_course_run_status(apps, schema_editor):
    CourseRun = apps.get_model('courses', 'CourseRun')
    now = timezone.now().date()

    for course_run in CourseRun.objects.all():
        if course_run.end_date < now:
            course_run.status = 'completed'
        else:
            course_run.status = 'active'
        course_run.save()


def reverse_set_course_run_status(apps, schema_editor):
    CourseRun = apps.get_model('courses', 'CourseRun')
    CourseRun.objects.all().update(status='active')


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0014_courserun_course_level_courserun_instructor_and_more'),
    ]

    operations = [
        migrations.RunPython(set_course_run_status, reverse_set_course_run_status),
    ]
