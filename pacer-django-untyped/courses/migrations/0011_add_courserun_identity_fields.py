# Generated migration for CourseRun identity fields

from datetime import date
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def set_course_run_status(apps, schema_editor):
    """
    Set status for existing course runs based on end_date.

    - Completed if the run's end date has passed
    - Active otherwise
    """
    CourseRun = apps.get_model('courses', 'CourseRun')

    today = date.today()
    cr_list = []

    for cr in CourseRun.objects.all():
        if cr.end_date < today:
            cr.status = 'completed'
        else:
            cr.status = 'active'
        # Identity attributes (semester, study_program, course_level, instructor)
        # are left as NULL/NOT SET for existing runs
        cr_list.append(cr)

    CourseRun.objects.bulk_update(cr_list, ['status'])


def reverse_set_status(apps, schema_editor):
    """Reverse migration - clear status field."""
    CourseRun = apps.get_model('courses', 'CourseRun')
    CourseRun.objects.update(status='')


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_convert_points_to_percentage'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add the new fields with default values first
        migrations.AddField(
            model_name='courserun',
            name='instructor',
            field=models.ForeignKey(blank=True, help_text='Assigned instructor for this course run', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='taught_course_runs', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='courserun',
            name='semester',
            field=models.CharField(blank=True, help_text="Semester identifier (e.g., '2026-WS', '2026-SS')", max_length=10, null=True),
        ),
        migrations.AddField(
            model_name='courserun',
            name='study_program',
            field=models.CharField(blank=True, choices=[('BIF', 'BIF'), ('BWI', 'BWI')], help_text='Study program (BIF or BWI)', max_length=10, null=True),
        ),
        migrations.AddField(
            model_name='courserun',
            name='course_level',
            field=models.CharField(blank=True, choices=[('PRO-1', 'PRO-1'), ('PRO-2', 'PRO-2')], help_text='Course level (PRO-1 or PRO-2)', max_length=10, null=True),
        ),
        migrations.AddField(
            model_name='courserun',
            name='status',
            field=models.CharField(choices=[('active', 'Active'), ('completed', 'Completed'), ('demo', 'Demo')], default='active', help_text='Current status of this course run', max_length=20),
        ),

        # Run data migration to set status based on end_date
        migrations.RunPython(set_course_run_status, reverse_set_status),
    ]