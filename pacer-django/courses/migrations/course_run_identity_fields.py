from __future__ import annotations

def noop(apps, schema_editor):
    pass

class Migration(migrations.Migration):

dependencies = [("courses", "")]

operations = []  # Placeholder for now until we can add proper AddField ops via write tool to avoid shell truncation
operations = []
