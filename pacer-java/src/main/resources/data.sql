-- Composite unique indexes.
-- The Hibernate SQLite community dialect does not emit @Index DDL, so we create
-- the composite unique indexes here. This runs after Hibernate schema creation
-- (spring.jpa.defer-datasource-initialization=true).
-- IF NOT EXISTS keeps it idempotent across restarts (ddl-auto=update).
CREATE UNIQUE INDEX IF NOT EXISTS ux_units_course_running ON units (course_id, running_number);
CREATE UNIQUE INDEX IF NOT EXISTS ux_tests_course_running ON tests (course_id, running_number);
CREATE UNIQUE INDEX IF NOT EXISTS ux_course_users_user_course ON course_users (user_id, course_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_cre_user_run ON course_run_enrollments (user_id, course_run_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_unit_progress_user_unit ON unit_progress (user_id, unit_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_lgp_user_goal ON learning_goal_progress (user_id, learning_goal_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_test_reg_user_test_date ON test_registrations (user_id, test_id, test_date_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_car_user_course ON course_access_requests (user_id, course_id);

-- Migration: 002 — identity-bearing course runs
-- Add new columns if they do not yet exist (idempotent; ignored on subsequent runs).
ALTER TABLE course_runs ADD COLUMN semester TEXT;
ALTER TABLE course_runs ADD COLUMN study_program TEXT;
ALTER TABLE course_runs ADD COLUMN course_level TEXT;
ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id);
ALTER TABLE course_runs ADD COLUMN status TEXT DEFAULT 'active';

-- Set initial status based on whether the run's offering period has ended.
-- Identity attributes (semester, study_program, course_level, instructor) are left
-- unset — they appear as "Needs review" until an operator fills them in.
UPDATE course_runs SET status = CASE
    WHEN end_date < date('now') THEN 'completed'
    ELSE COALESCE(status, 'active')
END
WHERE status IS NULL OR status = '' OR (status = 'active' AND end_date < date('now'));
