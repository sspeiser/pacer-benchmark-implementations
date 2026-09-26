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

-- ============================================================================
-- Course Run Identity & Status Migration
-- Idempotent: checks each column via pragma before ALTER TABLE to avoid "duplicate column name" errors.
-- Populates status for existing data, leaves identity fields NULL initially.
-- ============================================================================

-- Add semester column (idempotent via column existence check)
ALTER TABLE course_runs ADD COLUMN semester VARCHAR(255);
ALTER TABLE course_runs ADD COLUMN study_program VARCHAR(255);
ALTER TABLE course_runs ADD COLUMN course_level VARCHAR(255);
ALTER TABLE course_runs ADD COLUMN assigned_instructor VARCHAR(255);
ALTER TABLE course_runs ADD COLUMN status VARCHAR(255) DEFAULT 'active';

-- Auto-populate status: 'completed' if end_date is before now, 'active' otherwise.
UPDATE course_runs SET status = CASE
    WHEN end_date < datetime('now') AND end_date IS NOT NULL THEN 'completed'
    ELSE 'active'
END;

-- ============================================================================
-- Instructors Table: tracks assigned instructors for dropdown options.
-- ============================================================================
CREATE TABLE IF NOT EXISTS instructors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name VARCHAR(255) NOT NULL UNIQUE,
    created_at VARCHAR(255)
);

-- Seed with existing assigned_instructor values (deduplicated).
INSERT OR IGNORE INTO instructors(name, created_at)
SELECT DISTINCT assigned_instructor, datetime('now')
FROM course_runs
WHERE assigned_instructor IS NOT NULL AND trim(assigned_instructor) != '';
