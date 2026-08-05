ALTER TABLE course_runs ADD COLUMN semester TEXT; -- Format YY-WS or null for demo runs (R7 exemption)

ALTER TABLE course_runs ADD COLUMN study_program TEXT;
ALTER TABLE course_runs ADD COLUMN course_level TEXT;

ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER;
ALTER TABLE course_runs ADD COLUMN status TEXT;
