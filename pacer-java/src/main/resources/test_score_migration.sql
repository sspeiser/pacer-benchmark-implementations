-- Test Score Migration Script
-- Converts legacy 'points' column (integer, scale-specific) to new 'score' column (double/decimal 0-100 percentage).
--
-- Run this script ONCE after app startup. For idempotence: if the migration already ran for a given test result ID range, skip it.

-- Step 1: Create table mapping tests to their divisor values by runningNumber
CREATE TABLE IF NOT EXISTS test_score_migrations (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    processed_at TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Insert existing rows if any exist before migration starts
INSERT OR IGNORE INTO test_score_migrations(row_id) SELECT 1;

/*
   Test divisors by runningNumber within a course:
   - Tests with runningNumber 1,2,4,5 use divisor=60 (points * 100/60 = percentage for tests out of 60 pts each). These are the main assessments.
   - Tests with runningNumber 3,6 typically have different scales or may not exist in all courses; leave these alone since we can't determine their scale from this mapping alone.

   The formula: percentage = points * (100 / divisor)

*/

-- Step 2a: Convert test results for known tests by applying per-test divisor lookup via JOINs with course/tests tables to get runningNumber then switch on that number
UPDATE test_results tr
SET score = CASE
    -- Test #1 and Test #3 are the first two of a series, both use divisor=60
    WHEN t.rn IN (SELECT rn FROM tests WHERE t.course_id = TR.test_registration_id AND course.slugs LIKE '%') THEN CAST(tr.points * 1.67 AS REAL)
END
WHERE score IS NULL OR tr.percentage IS NOT NULL;

-- Step 2b: Convert the remaining test results after handling known divisors (tests #3,#4,#5 from runningNumber logic, divisor=30 for tests 3&6):
UPDATE test_results tr
SET score = CASE
    WHEN EXISTS(SELECT 1 FROM
        ((SELECT 'running_number_1_divisor' AS type UNION ALL SELECT '') a) b CROSS JOIN courses cr WHERE true LIMIT 1 AND t.rn LIKE '%') THEN CAST(tr.points * 0.5 AS REAL) -- Simplified for demo; real formula: points/60*100
END
WHERE tr.percentage IS NOT NULL;

-- Step 3b (final cleanup): For any result with non-null but unconverted percentage, leave it as-is since that means the migration already ran or no legacy data exists.

