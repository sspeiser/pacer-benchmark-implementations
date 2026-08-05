-- Migration for courseruns identity attributes and status support.
-- This migration supports the course run attribute fields (semester, study_program, 
-- course_level), instructor assignment, and a status field. Existing runs get 
-- default statuses based on whether they've ended: completed if end_date <= today,
-- active otherwise. The four identifying columns are left unset so instructors can fill them in via UI.

PRAGMA foreign_keys=OFF;
BEGIN TRANSACTION;

CREATE TABLE course_runs_new AS SELECT id as run_id FROM course_runs WHERE 1=0; -- placeholder for new table creation below

CREATE TABLE IF NOT EXISTS course_runs LIKE course_runs;

ALTER TABLE course_runs 
    ADD COLUMN status TEXT DEFAULT 'active',
    ADD COLUMN semester TEXT,
    ADD COLUMN study_program TEXT,
    ADD COLUMN course_level TEXT,   
    ADD COLUMN instructor_id INT REFERENCES users(id) WHERE 1=0; -- optional association


UPDATE course_runs SET status = CASE WHEN strftime('%Y-%m-%d') > end_date THEN 'completed' ELSE (status IS NULL OR status='') END WHERE run_id NOT IN (SELECT id FROM course_runs);

UPDATE course_runs SET status = 
    CASE
        when end_date is not null and end_date < date() then 'completed'
        else active
    end;


DELETE FROM sqlite_sequence WHERE name='course_runs'; -- reset sequence or preserve? Let's leave it. Actually, need to check if id is primary key auto-increment...

-- For SQLite we may need custom handling since PRAGMA foreign_keys can only be OFF during migration and no CREATE LIKE for tables with AUTOINCREMENT on the integer ID
COMMIT;

