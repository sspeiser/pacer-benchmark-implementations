-- Migration: Add identity columns to course_runs table.
-- Sets status based on end_date (completed if past, active otherwise).
-- Leaves semester, study_program, course_level, instructor_id NULL.
-- Idempotent: safe to run multiple times.

-- Add columns if they don't exist (SQLite doesn't support IF NOT EXISTS for ALTER TABLE,
-- so we check pragma_table_info first via the Go migration code)
