-- Composite unique indexes.
-- The Hibernate SQLite community dialect does not emit @UniqueConstraint or
-- @Index DDL, so we create the composite unique indexes here. This runs after
-- Hibernate schema creation (spring.jpa.defer-datasource-initialization=true).
-- IF NOT EXISTS keeps it idempotent across restarts (ddl-auto=update).
CREATE UNIQUE INDEX IF NOT EXISTS ux_units_course_running ON units (course_id, running_number);
CREATE UNIQUE INDEX IF NOT EXISTS ux_tests_course_running ON tests (course_id, running_number);
CREATE UNIQUE INDEX IF NOT EXISTS ux_course_users_user_course ON course_users (user_id, course_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_cre_user_run ON course_run_enrollments (user_id, course_run_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_unit_progress_user_unit ON unit_progress (user_id, unit_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_lgp_user_goal ON learning_goal_progress (user_id, learning_goal_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_test_reg_user_test_date ON test_registrations (user_id, test_id, test_date_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_car_user_course ON course_access_requests (user_id, course_id);

-- === Migration: Set status on existing course_runs based on dates ===
-- Runs that have already ended are marked COMPLETED; all others stay ACTIVE.
-- New identity columns (semester, study_program, course_level) remain NULL,
-- triggering "Needs review" in the UI until filled in by an instructor.
-- This UPDATE is idempotent: it only affects rows whose status hasn't been
-- explicitly set yet (i.e., still holding the JPA default 'ACTIVE').
UPDATE course_runs SET status = 'Completed'
WHERE status IS NULL OR status = 'Active'
  AND end_date < date('now');
