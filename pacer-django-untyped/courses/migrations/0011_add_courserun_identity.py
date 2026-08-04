# Generated migration for course run identity fields

from datetime import date

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def set_initial_status(apps, schema_editor):
    """
    Set initial status based on end_date.
    
    - Completed if the offering period has ended (end_date < today)
    - Active otherwise
    """
    CourseRun = apps.get_model('courses', 'CourseRun')
    today = date.today()
    
    for course_run in CourseRun.objects.all():
        if course_run.end_date and course_run.end_date < today:
            course_run.status = 'completed'
        else:
            course_run.status = 'active'
        course_run.save(update_fields=['status'])


def reverse_set_status(apps, schema_editor):
    """Reverse migration - set status back to Active for all runs."""
    CourseRun = apps.get_model('courses', 'CourseRun')
    CourseRun.objects.update(status='active')


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_convert_points_to_percentage'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add semester field (nullable, blank for existing runs)
        migrations.AddField(
            model_name='courserun',
            name='semester',
            field=models.CharField(
                blank=True,
                max_length=10,
                null=True,
                help_text='e.g., "2026-WS" or "2026-SS"',
            ),
        ),
        
        # Add study_program field with choices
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
        
        # Add course_level field with choices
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
        
        # Add instructor field (nullable for existing runs)
        migrations.AddField(
            model_name='courserun',
            name='instructor',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='taught_course_runs',
                to=settings.AUTH_USER_MODEL,
                help_text='Assigned instructor for this course run',
            ),
        ),
        
        # Add status field with default Active
        migrations.AddField(
            model_name='courserun',
            name='status',
            field=models.CharField(
                choices=[('active', 'Active'), ('completed', 'Completed'), ('demo', 'Demo')],
                default='active',
                max_length=20,
                help_text='Current status of this course run',
            ),
        ),
        
        # Run data migration to set initial status based on end_date
        migrations.RunPython(set_initial_status, reverse_set_status),
    ]
