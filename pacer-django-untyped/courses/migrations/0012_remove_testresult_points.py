"""Drop the old points column after converting data to score."""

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
