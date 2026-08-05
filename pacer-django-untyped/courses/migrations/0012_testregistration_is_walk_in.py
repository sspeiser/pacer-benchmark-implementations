from django.db import migrations, models


def mark_walk_ins(apps, schema_editor):
    """Retroactively flag registrations made at or after the test date."""
    TestRegistration = apps.get_model("courses", "TestRegistration")
    for reg in TestRegistration.objects.select_related("test_date"):
        if reg.registered_at >= reg.test_date.scheduled_at:
            reg.is_walk_in = True
            reg.save(update_fields=["is_walk_in"])


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0011_courserun_identity"),
    ]

    operations = [
        migrations.AddField(
            model_name="testregistration",
            name="is_walk_in",
            field=models.BooleanField(
                default=False,
                help_text=(
                    "True when the registration was made at or after "
                    "the test's scheduled time."
                ),
            ),
        ),
        migrations.RunPython(mark_walk_ins, elidable=True),
    ]
