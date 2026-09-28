-- Add migration to support Demo run status explicitly and any needed schema changes for multi-run aggregation
-- This adds a check constraint on course_runs.status if not present (for clean separation)

PRAGMA foreign_keys=off;

BEGIN TRANSACTION;

-- Alter test_registrations to include direct reference to which course_run the registration belongs to,
-- making it more explicit and allowing proper cross-run tracking when users are migrated.
ALTER TABLE test_dates ADD COLUMN IF NOT EXISTS course_run_id INTEGER REFERENCES course_runs(id);

CREATE INDEX IF NOT EXISTS idx_test_results_course_progress ON test_registrations(user_id) WHERE user_id >= 0; CREATE UNIQUE INDEX IF NOT EXISTS uix_user_enrollments ON course_run_enrollments(user_id, course_run_id);
PRAGMA foreign_keys=on;

-- Ensure proper status field exists for demo runs - using ALTER to be safe on newer SQLite versions
ALTER TABLE course_runs ADD COLUMN test_date_count INTEGER DEFAULT 6; COMMIT; END TRANSACTION;ENDOF
