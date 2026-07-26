-- Composite unique indexes.
-- The Hibernate SQLite community dialect does not emit @UniqueConstraint or
-- @Index DDL, so we create the composite unique indexes here. This runs after
-- Hibernate schema creation (spring.jpa.defer-datasource-initialization=true).
-- IF NOT EXISTS keeps it idempotent across restarts (ddl-auto=update).

-- Schema migration: add identity columns to course_runs table.
-- These run AFTER Hibernate DDL - if Hibernate already added them, these will fail silently
-- thanks to continue-on-error=true in application.properties.
ALTER TABLE course_runs ADD COLUMN semester VARCHAR(20);
ALTER TABLE course_runs ADD COLUMN study_program VARCHAR(20);
ALTER TABLE course_runs ADD COLUMN course_level VARCHAR(20);
ALTER TABLE course_runs ADD COLUMN instructor_id BIGINT;
ALTER TABLE course_runs ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'active';

-- Set completed status for runs whose offering period has ended.
UPDATE course_runs SET status = 'completed'
WHERE end_date IS NOT NULL AND date(end_date) < date('now')
  AND (status IS NULL OR status = '' OR status = 'active');

CREATE UNIQUE INDEX IF NOT EXISTS ux_units_course_running ON units (course_id, running_number);
CREATE UNIQUE INDEX IF NOT EXISTS ux_tests_course_running ON tests (course_id, running_number);
CREATE UNIQUE INDEX IF NOT EXISTS ux_course_users_user_course ON course_users (user_id, course_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_cre_user_run ON course_run_enrollments (user_id, course_run_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_unit_progress_user_unit ON unit_progress (user_id, unit_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_lgp_user_goal ON learning_goal_progress (user_id, learning_goal_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_test_reg_user_test_date ON test_registrations (user_id, test_id, test_date_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_car_user_course ON course_access_requests (user_id, course_id);
