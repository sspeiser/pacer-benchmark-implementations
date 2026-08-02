-- Migration: Add identity columns to course_runs (semester, study_program, course_level, instructor_id, status)
-- Foreign keys are disabled/re-enabled within this script.
-- Must be run as a single transaction via db.Exec().

PRAGMA foreign_keys = OFF;

CREATE TABLE course_runs_new (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  course_id INTEGER NOT NULL,
  title TEXT NOT NULL,
  start_date TEXT NOT NULL,
  end_date TEXT NOT NULL,
  weeks INTEGER NOT NULL DEFAULT 12,
  excluded_weeks TEXT NOT NULL DEFAULT '[]',
  test_date_count INTEGER NOT NULL DEFAULT 6,
  enrollment_open INTEGER NOT NULL DEFAULT 1,
  semester TEXT,
  study_program TEXT,
  course_level TEXT,
  instructor_id INTEGER,
  status TEXT NOT NULL DEFAULT 'active'
);

INSERT INTO course_runs_new (id, course_id, title, start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open, semester, study_program, course_level, instructor_id, status)
SELECT
  id, course_id, title, start_date, end_date, weeks, excluded_weeks, test_date_count, enrollment_open,
  NULL, NULL, NULL, NULL,
  CASE WHEN end_date < date('now') THEN 'completed' ELSE 'active' END
FROM course_runs;

DROP TABLE course_runs;

ALTER TABLE course_runs_new RENAME TO course_runs;

PRAGMA foreign_keys = ON;
