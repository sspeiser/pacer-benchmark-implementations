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

-- Migration: points -> percentage (idempotent)
-- Only run if percentage is NULL and points has data
-- NOTE: This migration assumes the points column exists. On new schemas where
-- the column doesn't exist, this will be a no-op due to Hibernate's ddl-auto=update.
-- The migration should only run when an old database schema is being upgraded.
UPDATE test_results
SET percentage = CASE
    WHEN (SELECT t.running_number FROM tests t
          JOIN test_registrations tr ON t.id = tr.test_id
          WHERE tr.id = test_results.test_registration_id) IN (1, 2, 4, 5)
         AND test_results.points IS NOT NULL
    THEN CAST(test_results.points AS REAL) / 60.0 * 100.0
    WHEN (SELECT t.running_number FROM tests t
          JOIN test_registrations tr ON t.id = tr.test_id
          WHERE tr.id = test_results.test_registration_id) IN (3, 6)
         AND test_results.points IS NOT NULL
    THEN CAST(test_results.points AS REAL) / 30.0 * 100.0
    ELSE percentage
END
WHERE percentage IS NULL;

-- Migration: set status on course runs (idempotent)
-- If status is NULL, set it based on end_date: Completed if ended, otherwise Active
UPDATE course_runs
SET status = CASE
    WHEN end_date < date('now') THEN 'Completed'
    ELSE 'Active'
END
WHERE status IS NULL;
