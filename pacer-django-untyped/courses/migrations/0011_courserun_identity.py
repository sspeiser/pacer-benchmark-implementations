"""
Migration adding identity-bearing attributes to CourseRun.

Adds semester, study_program, course_level, instructor, and status fields.
Sets status based on existing start/end dates: Completed if ended, else Active.
Leaves other identity attributes unset (null).
"""

from django.db import migrations, models
import django.db.models.deletion


def set_initial_status(apps, schema_editor):
    """
    Set status for existing runs based on their end_date.
    Completed if the end date is in the past, else Active.
    """
    from django.utils import timezone

    CourseRun = apps.get_model('courses', 'CourseRun')
    now = timezone.now().date()

    completed = CourseRun.objects.filter(end_date__lt=now)
    active = CourseRun.objects.filter(end_date__gte=now)

    completed.update(status="completed")
    active.update(status="active")


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0001_initial'),
        ('courses', '0010_remove_testresult_points_testresult_percentage_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='courserun',
            name='semester',
            field=models.CharField(blank=True, help_text='e.g., 2026-WS (year + SS/WS)', max_length=20, null=True),
        ),
        migrations.AddField(
            model_name='courserun',
            name='study_program',
            field=models.CharField(
                blank=True,
                choices=[('BIF', 'BIF'), ('BWI', 'BWI')],
                max_length=10,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='course_level',
            field=models.CharField(
                blank=True,
                choices=[('PRO-1', 'PRO-1'), ('PRO-2', 'PRO-2')],
                max_length=10,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='instructor',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='taught_course_runs',
                to='accounts.user',
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='status',
            field=models.CharField(
                choices=[('active', 'Active'), ('completed', 'Completed'), ('demo', 'Demo')],
                default='active',
                max_length=10,
            ),
        ),
        migrations.RunPython(
            set_initial_status,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
