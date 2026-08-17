import django.db.models as models
from django.db import migrations


class Migration(migrations.Migration):

    initial = False

    dependencies = [
        ("courses", "0011_convert_testresult_points_to_percentage"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
