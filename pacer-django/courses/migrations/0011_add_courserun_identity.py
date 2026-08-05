from django.db import migrations, models


def set_initial_status(apps, schema_editor):
    """Set initial status based on end_date for existing course runs."""
    from datetime import date
    CourseRun = apps.get_model('courses', 'CourseRun')
    
    today = date.today()
    # Get all course runs with their current data
    for run in CourseRun.objects.all():
        if run.end_date and run.end_date < today:
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=['status'])


def reverse_set_status(apps, schema_editor):
    """Reverse migration - no-op since we can't determine original state."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_alter_testresult_score'),
    ]

    operations = [
        # Add new fields with exact definitions matching models.py
        
        migrations.AddField(
            model_name='courserun',
            name='semester',
            field=models.CharField(blank=True, help_text='Semester in format YYYY-SS or YYYY-WS (e.g., 2026-WS)', max_length=10, null=True),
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
            name='instructor',
            field=models.ForeignKey(blank=True, help_text='Instructor assigned to supervise this run', null=True, on_delete=models.SET_NULL, related_name='taught_course_runs', to='auth.user'),
        ),
        migrations.AddField(
            model_name='courserun',
            name='status',
            field=models.CharField(choices=[('active', 'Active'), ('completed', 'Completed'), ('demo', 'Demo')], default='active', help_text='Status of this course run', max_length=20),
        ),
        
        # Run data migration to set initial status based on end_date
        migrations.RunPython(set_initial_status, reverse_set_status, atomic=False),
    ]
