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

-- Course runs gain identity attributes and a status (spec 002). Hibernate's
-- ddl-auto=update already added the new nullable columns above this point;
-- here we only backfill the status of pre-existing runs, as a pure function
-- of their existing start/end dates. Identity attributes (semester, study
-- program, course level, instructor) are intentionally left NULL — no value
-- is fabricated — and are filled in later through the edit form.
-- Idempotent: only touches rows where status is still NULL, so a second run
-- changes nothing observable.
UPDATE course_runs SET status = 'completed' WHERE status IS NULL AND end_date < date('now');
UPDATE course_runs SET status = 'active' WHERE status IS NULL;
