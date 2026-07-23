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

-- Migration: Convert test results points to percentage
-- This runs after Hibernate updates the schema
UPDATE test_results
SET percentage = CASE
  WHEN points IS NULL THEN NULL
  WHEN (SELECT running_number FROM tests WHERE id = (
    SELECT test_id FROM test_registrations WHERE id = test_results.test_registration_id
  )) IN (1, 2, 4, 5) THEN CAST(points AS REAL) / 60.0 * 100.0
  WHEN (SELECT running_number FROM tests WHERE id = (
    SELECT test_id FROM test_registrations WHERE id = test_results.test_registration_id
  )) IN (3, 6) THEN CAST(points AS REAL) / 30.0 * 100.0
  ELSE CAST(points AS REAL)
END
WHERE percentage IS NULL AND points IS NOT NULL;
