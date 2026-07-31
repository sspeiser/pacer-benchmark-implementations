-- Composite unique indexes (IF NOT EXISTS for idempotency).
CREATE UNIQUE INDEX IF NOT EXISTS ux_units_course_running ON units (course_id, running_number);
CREATE UNIQUE INDEX IF NOT EXISTS ux_tests_course_running ON tests (course_id, running_number);
CREATE UNIQUE INDEX IF NOT EXISTS ux_course_users_user_course ON course_users (user_id, course_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_cre_user_run ON course_run_enrollments (user_id, course_run_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_unit_progress_user_unit ON unit_progress (user_id, unit_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_lgp_user_goal ON learning_goal_progress (user_id, learning_goal_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_test_reg_user_test_date ON test_registrations (user_id, test_id, test_date_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_car_user_course ON course_access_requests (user_id, course_id);

-- Migration: add score column and convert legacy points to percentage.
ALTER TABLE test_results ADD COLUMN score DOUBLE;

-- Convert points to percentage based on test's running number divisor.
UPDATE test_results SET score = points * (
  CASE (SELECT t.running_number FROM tests t
        JOIN test_registrations tr2 ON tr2.test_id = t.id
        WHERE tr2.id = test_results.test_registration_id)
    WHEN 1 THEN 100.0/60.0
    WHEN 2 THEN 100.0/60.0
    WHEN 3 THEN 100.0/30.0
    WHEN 4 THEN 100.0/60.0
    WHEN 5 THEN 100.0/60.0
    WHEN 6 THEN 100.0/30.0
    ELSE NULL
  END
) WHERE points IS NOT NULL;

-- Infer passed status from converted score (>=50% = passed).
UPDATE test_results SET passed = 1 WHERE score >= 50.0 AND passed IS NULL;
UPDATE test_results SET passed = 0 WHERE score < 50.0 AND score IS NOT NULL AND passed IS NULL;
