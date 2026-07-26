-- Schema migration: Add identity columns to course_runs table.
-- Runs BEFORE Hibernate DDL via spring.sql.init.schema-locations.
-- SQLite doesn't support IF NOT EXISTS for ALTER TABLE, but we use
-- continue-on-error=true so "duplicate column" errors are harmless.

ALTER TABLE course_runs ADD COLUMN semester VARCHAR(20);
ALTER TABLE course_runs ADD COLUMN study_program VARCHAR(20);
ALTER TABLE course_runs ADD COLUMN course_level VARCHAR(20);
ALTER TABLE course_runs ADD COLUMN instructor_id BIGINT;
ALTER TABLE course_runs ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'active';

-- Set completed status for runs whose offering period has ended.
UPDATE course_runs SET status = 'completed'
WHERE end_date IS NOT NULL AND end_date < date('now')
  AND (status IS NULL OR status = '' OR status = 'active');
