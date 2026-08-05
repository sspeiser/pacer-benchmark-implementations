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

-- Migration tracking table for percentage conversion of test results.
-- Idempotent: each migration marked done is never re-run.
CREATE TABLE IF NOT EXISTS schema_migrations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    migration_name TEXT UNIQUE NOT NULL,
    applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Migrate test_results.points from raw-score to percentage (0-100).
-- Tests 1,2,4,5 have divisor 60; tests 3,6 have divisor 30.
-- Null points stay null. Outside 1-6 test numbers are left unconverted.
UPDATE test_results
SET points = (
    SELECT CASE
        WHEN tr.points IS NULL THEN NULL
        WHEN t.running_number IN (1, 2, 4, 5) THEN CAST(tr.points AS REAL) / 60.0 * 100.0
        WHEN t.running_number IN (3, 6) THEN CAST(tr.points AS REAL) / 30.0 * 100.0
        ELSE tr.points
    END
    FROM test_results tr
    JOIN test_registrations reg ON reg.id = tr.test_registration_id
    JOIN tests t ON t.id = reg.test_id
    WHERE tr.id = test_results.id
)
WHERE test_results.points IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM schema_migrations WHERE migration_name = 'points_to_percentage');

INSERT INTO schema_migrations (migration_name)
SELECT 'points_to_percentage'
WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE migration_name = 'points_to_percentage');
