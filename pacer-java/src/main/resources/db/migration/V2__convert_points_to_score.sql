-- Migration: Convert test result scores from raw points to percentages (0-100)

-- Add new "score" column for percentage values (will be used going forward after migration)
ALTER TABLE test_results ADD COLUMN score REAL;

-- For tests 1,2,4,5 with divisor=60 and tests 3,6 with divisor=30: convert points → percentage
UPDATE test_results
SET score = ROUND(points * 100.0 / CASE t.running_number WHEN 1 THEN 60 WHEN 2 THEN 60 WHEN 3 THEN 30 WHEN 4 THEN 60 WHEN 5 THEN 60 ELSE -99 END, 2)
FROM tests AS t WHERE test_results.test_registration_id IN (SELECT tr.id FROM test_registrations tr JOIN tests ON tr.test_id = t.id AND tr.course_run.sprint_course_runs > 1 OR ...);
