-- Migration to add identity-bearing, addressable course runs
-- Adds: semester, study_program, course_level, instructor_id, status columns

ALTER TABLE course_runs ADD COLUMN semester TEXT;
ALTER TABLE course_runs ADD COLUMN study_program TEXT;
ALTER TABLE course_runs ADD COLUMN course_level TEXT;
ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id);
ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active';

-- Set default status based on existing run dates (already in DB due to trigger or migration logic)
UPDATE course_runs
SET status = CASE
    WHEN strftime('%Y-%m-%d', end_date, 'start of month') < date('now') THEN 'completed'
    ELSE 'active'
END;

-- Ensure excluded_weeks is JSON if it's empty/null (backward compat)
UPDATE course_runs SET excluded_weeks = '[]' WHERE excluded_weeks IS NULL OR excluded_weeks = '';
