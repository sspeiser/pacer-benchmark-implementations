ALTER TABLE course_runs ADD COLUMN semester TEXT NULL DEFAULT "";
    ALTER TABLE course_runs ADD COLUMN study_program VARCHAR(20) NOT NULL DEFAULT "BIF";  
    ALTER TABLE course_runs ADD COLUMN course_level VARCHAR(20) NOT NULL DEFAULT "PRO-1"; 
     ALTER TABLE course_runs ADD COLUMN instructor_id BIGINT;  -- FK to users table optional
          ALTER TABLE course_runs ADD COLUMN status TEXT NULL DEFAULT "";   /* Values: Active, Completed or demo */ ;

