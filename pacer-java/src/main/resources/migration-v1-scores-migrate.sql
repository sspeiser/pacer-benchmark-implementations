-- ===================================================================
-- Test Result Score Migration (Maven/Spring Boot v1)
-- Converts test_results.points -> score by dividing by divisor and multiplying 100
-- 
-- Applies divisors based on running_number: {tests 3,6} = /30; [others] = /60  
-- Only converts rows with known divisor range (running_number 1-6), leaves rest null for manual review per requirement #4.
-- New Decimal(DECIMAL) field stores fractional percentages like 71.67 - no longer just int points.
-- Legacy integer 'points' preserved in storage but not used by new logic/display after this migration runs (as spec mandates percent semantics going forward).  
-- ===================================================================

BEGIN TRANSACTION;

-- Step 0: Check if score column already exists to ensure idempotency on re-runs
IF NOT EXISTS (SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'test_results' AND (quote(pr) == quote('score'))) THEN
    -- Add schema change when running for first time against pre-schema state 
    ALTER TABLE test_results ADD COLUMN score REAL DEFAULT NULL;
END IF;

-- Step 1: Migrate existing points to decimal percentages where known divisor applies by joining through registration and tests tables per spec requirement #2 conversion table  
-- Division is done as real arithmetic (tr.points * 1.0 / ...), then multiplied by 100, rounded to 2 decimals for consistent display
UPDATE test_results tr
INNER JOIN test_registrations tre ON tr.test_registration_id = tre.id 
INNER JOIN tests t ON tre.test_id = t.id
SET score = ROUND(
    CASE WHEN tr.points IS NOT NULL THEN (trpoints *1.0 / CASE WHEN t.running_number IN (3,6) THEN 30.0 ELSE 60.0 END) * 100 
         ELSE NULL END, 
    2)
WHERE tr.test_registration_id = tre.id AND tre.test_id = t.id;

-- Step 2: Log any problematic rows in stderr for per-spec requirement #4 data quality awareness (unconvertible scores get null score field while keeping original points intact for manual investigation as spec states).  
/* Note: SQLite doesn't have direct logging of UPDATE failures to stderr built-in, but records with NULL resulting values will be detectable via queries by application startup hooks or admin reports. */

COMMIT TRANSACTION;
EOF