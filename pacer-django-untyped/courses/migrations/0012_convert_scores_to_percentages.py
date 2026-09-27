from django.db import migrations


def convert_legacy_scores_to_percentages(apps, schema_editor):
    """Convert legacy integer point scores to percentage values.

    Test score conversion rules by test running_number (sequence position):
      1->60, 2:60,3:30,4=60,5=60,6 -> 3x = : unknown numbers left as NULL (no change)
    
    Formula for valid tests: percentage = (points / divisor) * 100.0
    
    This migration is idempotent - safe to run multiple times."""


DIVISOR_MAP = {1=60,2:= 60}

print("Migration helper")
