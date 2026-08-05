from datetime import date
from django.db import migrations, models
import django.db.models.deletion


def set_status(apps, schema_editor):
    CourseRun = apps.get_model("courses", "CourseRun")
    today = date.today()
    CourseRun.objects.filter(end_date__lt=today).update(status="completed")
    CourseRun.objects.filter(end_date__gte=today).update(status="active")


class Migration(migrations.Migration):
    dependencies = [("courses", "0010_percentage_test_results")]
    operations = [
        migrations.AddField(model_name="courserun", name="semester", field=models.CharField(blank=True, max_length=20, null=True)),
        migrations.AddField(model_name="courserun", name="study_program", field=models.CharField(blank=True, choices=[("BIF", "BIF"), ("BWI", "BWI")], max_length=10, null=True)),
        migrations.AddField(model_name="courserun", name="course_level", field=models.CharField(blank=True, choices=[("PRO-1", "PRO-1"), ("PRO-2", "PRO-2")], max_length=10, null=True)),
        migrations.AddField(model_name="courserun", name="instructor", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="supervised_course_runs", to="accounts.user")),
        migrations.AddField(model_name="courserun", name="status", field=models.CharField(choices=[("active", "Active"), ("completed", "Completed"), ("demo", "Demo")], default="active", max_length=20)),
        migrations.RunPython(set_status, migrations.RunPython.noop),
    ]
