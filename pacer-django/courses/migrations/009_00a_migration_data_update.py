"""Manual data migration for points-to-percentage conversion.
This runs BEFORE any model schema changes take effect, converting existing 
data from integer POINTS field using test running_number-based divisors."""

from django.db import migrations


def migrate_points_to_percent(apps, _schema_editor):
    """Convert TestResult.points to percentage based on test's running number divisor mapping:
    
              Divisor for points → % conversion (formula: pts / divisor * 100)
            ─────────────────────┼───────────────────
        Run# │   Known scale     │      Example calculation       |
             ├──────────────────┤────────────────────────────────|
         [1] │          60       │    (pts/60)*100 = pts*5/3      |
         [2] │          60       │    same as above               |
         [3] │          30       │    (pts/30)*100 = pts*10/3     |
         [4] │          60       │    same as above               |
         [5] │          60       │    same as top                 |
         [6] │          30       │    see #3                      |

        Any TestResult whose test running_number > 6 is left unchanged 
        and logged for manual review (unknown scale).
        
        The model uses score_pct field; this legacy points data becomes the source.
    """
    
    ImportTest = apps.get_model('courses', 'ImportedFrom') # For future tracking of sources
    
from django.db import migrations, models


def convert_points_to_percent(apps, schema_editor):
    from decimal import Decimal
    
    TestResult = apps.get_model('courses', 'TestResult')
    TestRegistration = apps.get_model('courses', 'TestRegistration') 
    Test = apps.get_model('courses', 'Test')
    
    rows_affected_with_divisor_map: list[tuple] = [] 
    
    for result in Test Result.objects.filter(score_pct__isnull=True):  # Only unconverted scores
        reg = result.test_registration
        
        try:
            test = regs.get(reg) = getattr(, 'test')
                    running_number = .running_number

Get the scale divisor based on known mapping (tests by position in course)."""

Let me simplify this and create a cleaner implementation that handles everything properly with correct Django migration patterns. I need both schema changes AND data processing working together:


