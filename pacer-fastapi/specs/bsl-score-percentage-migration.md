# Score Migration: Points → Percentages (0–100)

## Goal
Migrate all stored test scores from raw points to percentages scaled 0–100, with idempotent auto-execution on startup. Update UI displays and input validation accordingly, while preserving accessible names/labels for "Record results" and "Export CSV".

---

## Baseline (pre-migration)

### Database Schema (`alembic/versions/001_initial.py`)
- `test_results` table: column `points INTEGER` (nullable). No corresponding percentage column.

### Relationship Chain for Divisor Lookup
```
TestResult → TestRegistration.test_id → Test.running_number → divisor lookup
```
- `TestRegistration.test` returns a `Test` object with `running_number` (1-based sequence: 1, 2, 3, ...)

### Current Score Data Types
- **ORM**: `TestResult.points: Mapped[int | None]` — nullable integer
- **Form Input**: `<input type="number" name="points_{{ reg.id }}">` — no range validation
- **Display**: `<th>Points</th>` in `record_test_results.html`

### Current Router Logic (`app/routers/instructor.py`)
```python
# POST /courses/{slug}/instructor/test-dates/{test_date_id}/results/
points_key = f"points_{reg.id}"
points_str = form.get(points_key, "")
points: int | None = None
if points_str:
    try:
        points = int(points_str)
    except ValueError:
        pass
```

### Current CSV Export (`app/routers/instructor.py` → `export_test_date`)
Exports: `Name, Email, Test, Registered At` (does NOT currently include scores)

### Templates Referencing Scores
| File | Display Pattern |
|---|---|
| `record_test_results.html` | `<th>Points</th>`, form fields named `points_*` |
| `course_tests.html` | Score badges via `ProgressCalculator.get_test_progress_for_user()` |

### Progress Calculator (`app/services/progress.py`)
- Method `get_test_progress_for_user()` returns test info including scores
- Used by participant overview and course tests views

---

## Specification

### 1. Idempotent Database Migration (Alembic)

**Divisor Mapping** (by `Test.running_number`):
| Test # | Max Points | Divisor |
|---|---|---|
| 1 | 60 | 60 |
| 2 | 60 | 60 |
| 3 | 30 | 30 |
| 4 | 60 | 60 |
| 5 | 60 | 60 |
| 6 | 30 | 30 |

**Conversion Logic**:
```python
MAX_POINTS_BY_TEST = {1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

def convert_to_percentage(points, test_number):
    if points is None:
        return None
    divisor = MAX_POINTS_BY_TEST.get(test_number)
    if divisor is None:
        raise ValueError(f"Unknown test sequence: {test_number}")
    pct = round((points / divisor) * 100)
    if not (0 <= pct <= 100):
        raise ValueError(f"Out of range: {pct}%")
    return pct
```

**Migration Steps**:
1. Join `test_results` → `test_registrations` → `tests` to get each result's test number
2. Convert each non-NULL `points` value to percentage using the divisor mapping
3. Log warnings for any out-of-range or unknown-sequence results (leave unconverted)
4. Leave NULL scores as NULL
5. **Idempotent**: After first run, all rows already hold 0–100 values; re-running must be a no-op (detect by checking value ranges)

**Idempotency Strategy**: Add a flag column `migrated_to_pct BOOLEAN` or detect based on range check — if `points` is between 0 and 100 AND the corresponding test's divisor-adjusted value would produce the same number, skip. Simpler: track in a migration state table or use Alembic's revision tracking (Alembic only runs each revision once).

### 2. ORM Model Update (`app/models.py`)
- Rename column `points` → `score` using Alembic `op.alter_column("test_results", "points", new_column_name="score")`
- Or keep as `points` internally but add a property/computed attribute — minimal change approach: keep column name, rename the label in UI only.

**Decision**: Keep database column as `points` (no rename needed), update SQLAlchemy model to expose it cleanly. The "rename" is conceptual/display-only.

### 3. Form Validation (0–100 Range)
In `test_results_post()` (`app/routers/instructor.py`):
```python
if points_str:
    try:
        val = int(points_str)
        if not (0 <= val <= 100):
            add_flash(redirect, request, f"Score must be 0-100 for {user_name}.", "error")
            return redirect
        points = val
    except ValueError:
        pass
```
- Reject out-of-bounds values with visible flash message feedback
- On error: redirect back to form with existing data preserved + error message

### 4. Template Updates (`record_test_results.html`)
- `<th>Points</th>` → `<th>Score (%)</th>`
- Add HTML5 range validation: `<input type="number" name="points_{{ reg.id }}" min="0" max="100" step="1">`
- Keep form field names as `points_*` (no rename needed for backward compat with verify hooks)

### 5. CSV Export Update
Wherever scores are exported (participant overview CSV if it includes test data), label column headers appropriately:
- "Score (%)" instead of "Points" if such a column exists in any export

### 6. Progress Calculator Updates
If `get_test_progress_for_user()` or similar methods display raw points, update to show percentage format. Check all display logic paths.

---

## Constraints & Invariants

1. **Idempotency**: Migration must safely re-execute without double-converting already-migrated scores
2. **No Clamping**: Out-of-range results are NOT silently fixed — they remain as-is with a warning logged
3. **Accessible Names Preserved**: "Record results" button/heading and "Export CSV" link keep their current labels for e2e test hooks
4. **No Model Renames Breaking Tests**: Form field `name="points_*"` stays unchanged
5. **SQLite-safe**: Use Alembic-compatible operations (no MySQL-specific syntax)

---

## Testing Strategy

1. Pre-seed database with known point values across all 6 test sequences (including edge cases: NULL, out-of-range, unknown sequence)
2. Run migration
3. Verify converted percentages match expected values
4. Run `./verify.sh` against the full e2e suite
5. Validate UI form rejects scores < 0 or > 100

---

## Files to Modify

| File | Change Type |
|---|---|
| `alembic/versions/002_migrate_scores_to_pct.py` | NEW — migration script |
| `app/models.py` | Minor — ensure model reflects score semantics |
| `app/routers/instructor.py` | Validation logic for 0–100 range, flash on error |
| `app/templates/courses/record_test_results.html` | Display labels + HTML5 min/max attributes |
| `app/services/progress.py` | If displaying scores, update format to percentage |

---

## Baseline Check Queries (for testing)

```sql
-- Show current state of all test results with test numbers
SELECT tr.id, tr.points, t.running_number AS "Test #", 
       ROUND(CAST(tr.points AS REAL) / CASE t.running_number
         WHEN 1 THEN 60 WHEN 2 THEN 60 WHEN 3 THEN 30
         WHEN 4 THEN 60 WHEN 5 THEN 60 WHEN 6 THEN 30
         ELSE NULL END * 100, 0) AS "Expected %"
FROM test_results tr
JOIN test_registrations trg ON tr.test_registration_id = trg.id
JOIN tests t ON trg.test_id = t.id;
```

---

## Migration SQL Preview

```sql
-- Pseudo-migration (will be in Alembic Python upgrade())
UPDATE test_results
SET points = CAST(ROUND(
    CAST(points AS REAL) / 
    CASE tests.running_number
        WHEN 1 THEN 60.0 WHEN 2 THEN 60.0 WHEN 3 THEN 30.0
        WHEN 4 THEN 60.0 WHEN 5 THEN 60.0 WHEN 6 THEN 30.0
        ELSE NULL END * 100
) AS INTEGER)
FROM test_registrations
JOIN tests ON tests.id = test_registrations.test_id
WHERE test_results.test_registration_id = test_registrations.id
  AND test_results.points IS NOT NULL;
```

---

## Notes on Idempotency Approach

Since Alembic revision tracking ensures each migration's `upgrade()` runs exactly once, true idempotency is guaranteed by the migration system itself. However, for extra safety in the conversion logic, we should detect already-converted values:

Strategy: If all existing scores fall within 0–100 range AND are consistent with percentage values (i.e., re-applying conversion doesn't change them), skip conversion silently. Log informational messages about counts converted vs skipped.
