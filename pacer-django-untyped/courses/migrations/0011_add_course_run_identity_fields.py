"""Migration to add identity-bearing attributes to CourseRun."""

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def set_status_for_existing_runs(apps, schema_editor):
    """Set status based on whether the run's end_date has passed."""
    from datetime import datetime
    from django.utils import timezone
    
    CourseRun = apps.get_model('courses', 'CourseRun')
    now = timezone.now()
    
    for run in CourseRun.objects.all():
        if run.end_date and run.end_date < now.date():
            run.status = 'completed'
        else:
            run.status = 'active'
        run.save(update_fields=['status'])


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_remove_testresult_points_testresult_percentage_and_more'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # 1. Add semester field (null by default)
        migrations.AddField(
            model_name='courserun',
            name='semester',
            field=models.CharField(
                blank=True,
                help_text='Format: YYYY-SS or YYYY-WS (e.g., 2026-WS)',
                max_length=9,
                null=True,
            ),
        ),

        # 2. Add study program field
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

        # 3. Add course level field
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

        # 4. Add instructor field (FK to User)
        migrations.AddField(
            model_name='courserun',
            name='instructor',
            field=models.ForeignKey(
                blank=True,
                help_text='The assigned supervisor for this run',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='supervised_course_runs',
                to=settings.AUTH_USER_MODEL,
            ),
        ),

        # 5. Add status field
        migrations.AddField(
            model_name='courserun',
            name='status',
            field=models.CharField(
                choices=[('active', 'Active'), ('completed', 'Completed'), ('demo', 'Demo')],
                default='active',
                max_length=10,
            ),
        ),

        # 6. Set status for existing runs based on their end dates
        migrations.RunPython(
            set_status_for_existing_runs,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
