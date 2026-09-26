"""
Migration adding identity-bearing fields to CourseRun.

Adds:
- semester (text, nullable)
- study_program (select from BIF/BWI, nullable)
- course_level (select from PRO-1/PRO-2, nullable)
- instructor (FK to User, nullable)
- status (active/completed/demo, default active)

For existing runs:
- Sets status to 'completed' if end_date is in the past, otherwise 'active'
- Leaves semester, study_program, course_level, instructor unset (NULL)
"""

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def set_existing_run_statuses(apps, schema_editor):
    """
    Set status for existing course runs based on their end_date.
    If end_date is in the past, mark as 'completed', otherwise 'active'.
    Leaves identity attributes unset (NULL).
    """
    from django.utils import timezone
    
    CourseRun = apps.get_model('courses', 'CourseRun')
    now = timezone.now()
    
    for run in CourseRun.objects.all():
        if run.end_date < now.date():
            run.status = 'completed'
        else:
            run.status = 'active'
        # Only update status, leave identity attributes NULL
        run.save(update_fields=['status'])


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_testresult_points_to_percentage'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='courserun',
            name='semester',
            field=models.CharField(
                blank=True,
                help_text='Format: YYYY-SS or YYYY-WS',
                max_length=9,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='study_program',
            field=models.CharField(
                blank=True,
                choices=[('BIF', 'BIF'), ('BWI', 'BWI')],
                help_text='Study program for this run',
                max_length=20,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='course_level',
            field=models.CharField(
                blank=True,
                choices=[('PRO-1', 'PRO-1'), ('PRO-2', 'PRO-2')],
                help_text='Course level for this run',
                max_length=20,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='instructor',
            field=models.ForeignKey(
                blank=True,
                help_text='Assigned instructor/supervisor for this run',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='taught_course_runs',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='status',
            field=models.CharField(
                choices=[('active', 'Active'), ('completed', 'Completed'), ('demo', 'Demo')],
                default='active',
                help_text='Status of this course run',
                max_length=20,
            ),
        ),
        migrations.RunPython(set_existing_run_statuses, elidable=True),
    ]
