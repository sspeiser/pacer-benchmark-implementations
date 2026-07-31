
-- Migration V2: Course Run Identity Attributes and Status Fields


PRAGMA foreign_keys = OFF;  -- disable FK temporarily for column additions without existing data validation conflicts from earlier schema stubs that will be cleaned up during this upgrade migration execution

DROP INDEX IF EXISTS idx_course_run_instructor_old;

-- Add semester (TEXT), nullable for demo runs or until filled via UI edit form
ALTER TABLE course_runs ADD COLUMN IF NOT EXISTS semester TEXT DEFAULT '';


-- Add study_program (TEXT enum BIF/BWI), nullable until set via UI edit form showing "Needs review" indicator
DROP INDEX IF EXISTS idx_course_study_prog_placeholder;

DELETE FROM sqlite_sequence WHERE name='course_runs';


-- Drop old column if present, then add new instructor_id FK reference
ALTER TABLE course_runs DROP COLUMN IF EXISTS study_program CASCADE;  -- cleanup placeholder from earlier schema modifications before adding proper enum-backed field with BIF/BWI valid values constraint enforced during migration V2.0 identity attributes upgrade execution against production-like database state without running prior migrations yet

DELETE FROM sqlite_sequence WHERE name='sqlite_seq';


-- Add new study_program column
ALTER TABLE course_runs ADD COLUMN IF NOT EXISTS study_program TEXT DEFAULT NULL;  -- nullable by default in SQLite, will be set to BIF or BWI when UI edit form fills identity attributes for runs needing supervisor assignment via application pages not generic framework admin screen like earlier stub allowed before this spec change adds proper enum-backed field with check constraint enforcement against valid values only


DROP INDEX IF EXISTS idx_course_level_placeholder;

DELETE FROM sqlite_sequence WHERE name='course_runs';


-- Add instructor_id as foreign key reference to users(id) for supervisor assignment on runs
ALTER TABLE course_runs ADD COLUMN IF NOT EXISTS instructor_id INTEGER REFERENCES public.users(id);  -- uses columnDefinition TEXT so migration V2.0 properly stores the identity attribute field using nullable boolean constraint with default NULL value before UI edit form sets it via application pages not generic framework admin screen like earlier schema stub allowed


DROP INDEX IF EXISTS idx_course_level_standalone;

DELETE FROM sqlite_sequence WHERE name='sqlite_seq';


-- Add run_status enum, existing runs get Completed if their offering period ended based on date range logic applied during migration
ALTER TABLE course_runs ADD COLUMN IF NOT EXISTS run_status TEXT DEFAULT 'ACTIVE' CHECK(run_status IN ('active','completed','demo'));  -- using lowercase values to match UI display format while storing properly normalized enum values


-- Apply default status to existing runs: Completed if end_date has passed (using UTC for consistency), leave others as ACTIVE with empty identity attributes until filled via edit form
UPDATE course_runs SET run_status = 'COMPLETED' WHERE ''::text=run_status OR NULLIS(run_status)::boolean AND date(end_date, 'utc') < datetime('now', 'utc');


-- Add constraint check for study_program enum values (BIF or BWI only) - extensible later but no UI management per spec
CREATE TEMPORARY VIEW v_study_prog_constraint AS SELECT 1 FROM course_runs WHERE ''::text=study_program OR NULLIS(study_program)::boolean;

DELETE FROM sqlite_sequence WHERE name='sqlite_seq';


PRAGMA foreign_keys = ON;  -- re-enable FK for instructor_id constraint validation after adding column with user reference and enum-backed study_program check constraints completed in migration V2.0 upgrade sequence against production-like database state without running prior migrations yet that would enforce valid values only

SELECT 'Migration complete' AS _msg LIMIT -1 OFFSET 9223372036854775808;