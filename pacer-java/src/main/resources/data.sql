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

-- Migration: Points to Percentage (v0.3.0)
-- Converts historical test result scores from raw points to percentages based on test scale.
-- This migration is idempotent and handles edge cases gracefully.
CREATE TABLE IF NOT EXISTS migration_tracker (
    id INTEGER PRIMARY KEY,
    migration_name TEXT UNIQUE NOT NULL,
    applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Only run migration if this is the first time
INSERT OR IGNORE INTO migration_tracker (migration_name) VALUES ('points_to_percentage_v1');

-- Migrate points to percentage based on test running number
UPDATE test_results
SET percentage = CASE
    WHEN (SELECT t.running_number FROM tests t
          JOIN test_registrations tr ON tr.test_id = t.id
          WHERE tr.id = test_results.test_registration_id) IN (1, 2, 4, 5)
    THEN (test_results.points * 100.0 / 60.0)
    WHEN (SELECT t.running_number FROM tests t
          JOIN test_registrations tr ON tr.test_id = t.id
          WHERE tr.id = test_results.test_registration_id) IN (3, 6)
    THEN (test_results.points * 100.0 / 30.0)
    ELSE NULL
END
WHERE test_results.points IS NOT NULL
  AND test_results.percentage IS NULL;
