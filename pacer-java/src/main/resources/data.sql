-- Composite unique indexes for SQLite (Hibernate dialect doesn't emit them in DDL).
CREATE UNIQUE INDEX IF NOT EXISTS ux_units_course_running ON units (course_id, running_number);
CREATE UNIQUE INDEX IF NOT EXISTS ux_tests_course_running ON tests (course_id, running_number);
CREATE UNIQUE INDEX IF NOT EXISTS ux_course_users_user_course ON course_users (user_id, course_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_cre_user_run ON course_run_enrollments (user_id, course_run_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_unit_progress_user_unit ON unit_progress (user_id, unit_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_lgp_user_goal ON learning_goal_progress (user_id, learning_goal_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_test_reg_user_test_date ON test_registrations (user_id, test_id, test_date_id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_car_user_course ON course_access_requests (user_id, course_id);

-- =========================================================================
-- Migration: Convert test_results.points (raw integer) to score (0-100 %).
--
-- Divisor per test running_number: 60 for tests 1/2/4/5, 30 for tests 3/6.
-- Test numbers outside 1-6 are left unconverted with a warning.
-- Null scores stay null. Out-of-range conversions are surfaced (not clamped).
--
-- This runs after Hibernate DDL so the 'score' column already exists.
-- We populate it from 'points', convert to percentage, then drop 'points'.
-- =========================================================================

-- Populate new score column from existing points, converting to percentage.
-- Null points → null score (unchanged).
-- Test numbers 1-6 use known divisors; others are skipped and warned about.
UPDATE test_results
SET score = (
    SELECT CASE
        WHEN tr.points IS NULL THEN NULL
        ELSE (tr.points * 100.0) / (
            CASE t.running_number
                WHEN 1 THEN 60
                WHEN 2 THEN 60
                WHEN 3 THEN 30
                WHEN 4 THEN 60
                WHEN 5 THEN 60
                WHEN 6 THEN 30
                ELSE 0  -- will cause NULL via division guard below
            END
        )
    END
    FROM test_results tr
    INNER JOIN test_registrations reg ON reg.id = tr.test_registration_id
    INNER JOIN tests t ON t.id = reg.test_id
    WHERE tr.id = test_results.id
      AND t.running_number BETWEEN 1 AND 6
)
WHERE score IS NULL;

-- Warning: results whose test number falls outside 1-6 (no known divisor).
SELECT 'WARNING: Unmapped test number for result id=' || tr.id
       || ', points=' || COALESCE(CAST(tr.points AS TEXT), 'NULL')
       || ', test_running_number=' || t.running_number
FROM test_results tr
INNER JOIN test_registrations reg ON reg.id = tr.test_registration_id
INNER JOIN tests t ON t.id = reg.test_id
WHERE (t.running_number < 1 OR t.running_number > 6)
  AND tr.points IS NOT NULL;

-- Warning: results whose converted percentage is outside 0-100.
SELECT 'WARNING: Out-of-range score for result id=' || tr.id
       || ', points=' || tr.points
       || ', test_running_number=' || t.running_number
       || ', converted_score=' || CAST(tr.score AS TEXT)
FROM test_results tr
INNER JOIN test_registrations reg ON reg.id = tr.test_registration_id
INNER JOIN tests t ON t.id = reg.test_id
WHERE tr.score IS NOT NULL
  AND (tr.score < 0 OR tr.score > 100);

-- The 'points' column is kept in the entity as a legacy field (unmapped) so
-- Hibernate doesn't try to drop or recreate it. It serves no purpose after
-- migration and can be manually removed later.
