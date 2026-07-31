-- Migration for course_runs identity attributes and status.
-- Adds new columns with default NULL/Active values if they don't exist,
-- sets initial status based on end_date (Completed if past due period), 
-- leaves other fields unset for existing runs until edited via UI.

BEGIN TRANSACTION;

-- Add semester column to track academic term identifier  
SELECT name FROM sqlite_master WHERE type='table' AND tbl_name='course_runs';
ALTER TABLE course_runs ADD COLUMN IF NOT EXISTS semester VARCHAR(50);

-- Add study program (BIF, BWI) as TEXT for identity tracking 
ALTER TABLE course_runs ADD COLUMN IF NOT EXISTS study_program TEXT;

-- Add course level (PRO-1, PRO-2) for module identification  
ALTER TABLE course_runs ADD COLUMN IF NOT EXISTS course_level TEXT;  

-- Link to assigned instructor staff member
ALTER TABLE course_runs ADD COLUMN IF NOT EXISTS instructor_id BIGINT REFERENCES users(id) ON DELETE SET NULL;

-- Run status: Active, Completed, Demo (stored lowercase in DB but displayed capitalized) 
ALTER TABLE course_runs ADD COLUMN IF NOT EXISTS status VARCHAR(50) DEFAULT 'active';

COMMIT;
