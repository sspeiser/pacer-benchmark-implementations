# This migration adds support for multi-run enrollment, filtering demo runs and staff users.
"""
Migration supporting the multi-run enrollment specification.

This migration:
- Adds no schema changes (model already supports multiple enrollments per user)
- Only affects how existing data is queried/aggregated at application layer
"""

from django.db import migrations


def noop(apps, schema_editor):
    """No-op - this migration doesn't change the database schema."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0011_courserun_course_level_courserun_instructor_and_more'),
    ]

    operations = [
        migrations.RunPython(noop, noop),
    ]
