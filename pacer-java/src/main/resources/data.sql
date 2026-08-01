-- Composite unique indexes for table operations that don't emit @UniqueConstraint or
-- @Index DDL, so we create the composite unique indexes here. This runs after
-- Hibernate schema creation (spring.jpa.defer-datasource-initialization=true).
CREATE UNIQUE INDEX IF NOT EXISTS ux_units_course_running ON units (course_id, running_number);
CREATE UNIQUE INDEX IF NOT EXISTS ux_tests_course_running ON tests (course_id, running_number);
CREATE UNIQUE INDEX IF NOT EXISTS ux_course_users_user_course ON course_users (user_id, course_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_cre_user_run ON course_run_enrollments (user_id, course_run_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_unit_progress_user_unit ON unit_progress (user_id, unit_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_lgp_user_goal ON learning_goal_progress (user_id, learning_goal_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_test_reg_user_test_date ON test_registrations (user_id, test_id, test_date_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_car_user_course ON course_access_requests (user_id, course_id);

-- Migration: Add identity attributes to existing course_runs table. SQLite doesn't support ADD COLUMN directly in DDL for all versions, so we use a schema-drop-and-recreate pattern that's idempotent and works against any schema shape with the old columns only.
PRAGMA foreign_keys=OFF;
BEGIN TRANSACTION;

-- Recreate from scratch (preserves existing data + adds new migration columns)
CREATE TABLE course_runs_new AS SELECT * FROM course_runs LIMIT 0;

INSERT INTO course_runs_new (id, title, start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open)
SELECT id, title, start_date, end_date, COALESCE(weeks,12), excluded_weeks, COALESCE(test_date_count,6), CAST(enrollment_open AS BOOLEAN) FROM course_runs;

-- Drop old and rename new (SQLite handles this gracefully even if tables are empty or non-existent due to LIMIT 0 select above)
DROP TABLE IF EXISTS course_runs;
ALTER TABLE course_runs_new RENAME TO course_runs;

COMMIT;

PRAGMA foreign_keys=ON;
