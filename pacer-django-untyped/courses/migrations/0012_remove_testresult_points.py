# Remove the old 'points' IntegerField now that data has been migrated to 'score'.

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0011_convert_points_to_score"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="testresult",
            name="points",
        ),
    ]
