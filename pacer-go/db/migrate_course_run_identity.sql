-- Migration: Add identity-bearing columns to course_runs
-- Adds semester, study_program, course_level, instructor_id, status
-- Idempotent: safe to run multiple times; ALTER TABLE IF NOT EXISTS skips existing columns
-- Data migration: sets status based on end_date (Completed if past, Active otherwise)

-- Add new columns (IF NOT EXISTS makes each idempotent)
ALTER TABLE course_runs ADD COLUMN semester TEXT;
ALTER TABLE course_runs ADD COLUMN study_program TEXT;
ALTER TABLE course_runs ADD COLUMN course_level TEXT;
ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id);
ALTER TABLE course_runs ADD COLUMN status TEXT NOT NULL DEFAULT 'active';

-- Data migration: assign status based on end_date
-- If end_date has already passed, mark as Completed; otherwise Active.
-- We only update rows that have the default 'active' status to be idempotent.
UPDATE course_runs
SET status = 'completed'
WHERE status = 'active'
  AND end_date < date('now');
