# Add identity attributes and status to CourseRun


def set_status_based_on_dates(apps, schema_editor):
    """Set status based on whether the run's end_date has passed."""
    from django.utils import timezone

    CourseRun = apps.get_model("courses", "CourseRun")
    now = timezone.now().date()

    for run in CourseRun.objects.all():
        if run.end_date < now:
            run.status = "completed"
        else:
            run.status = "active"
        run.save(update_fields=["status"])


def reverse_status_set(apps, schema_editor):
    """Reverse is a no-op — idempotent."""
    pass


from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_convert_points_to_percentage'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Step 1: Add identity attribute fields (all nullable)
        migrations.AddField(
            model_name='courserun',
            name='semester',
            field=models.CharField(
                blank=True,
                help_text='Semester identifier (e.g., 2026-WS, 2026-SS)',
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
                help_text='Course level for this run',
                max_length=10,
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
        # Step 2: Add status field with default
        migrations.AddField(
            model_name='courserun',
            name='status',
            field=models.CharField(
                choices=[('active', 'Active'), ('completed', 'Completed'), ('demo', 'Demo')],
                default='active',
                help_text='Lifecycle status of this course run',
                max_length=10,
            ),
        ),
        # Step 3: Run data migration to set proper status for existing runs
        migrations.RunPython(
            code=set_status_based_on_dates,
            reverse_code=reverse_status_set,
        ),
    ]
