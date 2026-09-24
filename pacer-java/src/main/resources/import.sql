-- Create all tables if they don't exist.
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email VARCHAR(255) UNIQUE NOT NULL,
    username VARCHAR(255) NOT NULL,
    password VARCHAR(255) NOT NULL,
    first_name VARCHAR(255),
    last_name VARCHAR(255),
    is_staff INTEGER DEFAULT 0,
    is_superuser INTEGER DEFAULT 0,
    is_active INTEGER DEFAULT 1,
    date_joined TIMESTAMP
);

CREATE TABLE IF NOT EXISTS courses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title VARCHAR(255) NOT NULL,
    description TEXT,
    slug VARCHAR(255) UNIQUE NOT NULL,
    sprint_course_runs INTEGER DEFAULT 1,
    normal_course_runs INTEGER DEFAULT 2,
    marathon_course_runs INTEGER DEFAULT 3,
    created_at TIMESTAMP,
    updated_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS course_users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id BIGINT NOT NULL,
    course_id BIGINT NOT NULL,
    is_participant INTEGER DEFAULT 0,
    is_instructor INTEGER DEFAULT 0,
    pace VARCHAR(255) DEFAULT 'normal',
    UNIQUE(user_id, course_id)
);

CREATE TABLE IF NOT EXISTS course_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id BIGINT NOT NULL,
    title VARCHAR(255) NOT NULL,
    semester VARCHAR(255),
    study_program VARCHAR(255),
    course_level VARCHAR(255),
    instructor_id BIGINT,
    status VARCHAR(9) NOT NULL DEFAULT 'ACTIVE',
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    weeks INTEGER DEFAULT 12,
    excluded_weeks TEXT DEFAULT '[]',
    test_date_count INTEGER DEFAULT 6,
    enrollment_open INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS units (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id BIGINT NOT NULL,
    running_number INTEGER NOT NULL,
    title VARCHAR(255) NOT NULL,
    description TEXT,
    UNIQUE(course_id, running_number)
);

CREATE TABLE IF NOT EXISTS learning_goals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    unit_id BIGINT NOT NULL,
    display_order INTEGER DEFAULT 0,
    title VARCHAR(255) NOT NULL,
    description TEXT
);

CREATE TABLE IF NOT EXISTS material (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    unit_id BIGINT NOT NULL,
    display_order INTEGER DEFAULT 0,
    title VARCHAR(255),
    link TEXT
);

CREATE TABLE IF NOT EXISTS tests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id BIGINT NOT NULL,
    running_number INTEGER NOT NULL,
    title VARCHAR(255) NOT NULL,
    description TEXT,
    UNIQUE(course_id, running_number)
);

CREATE TABLE IF NOT EXISTS test_dates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_run_id BIGINT NOT NULL,
    scheduled_at TIMESTAMP NOT NULL,
    registration_deadline TIMESTAMP
);

CREATE TABLE IF NOT EXISTS test_registrations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id BIGINT NOT NULL,
    test_id BIGINT NOT NULL,
    test_date_id BIGINT NOT NULL,
    registered_at TIMESTAMP,
    UNIQUE(user_id, test_id, test_date_id)
);

CREATE TABLE IF NOT EXISTS test_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    test_registration_id BIGINT,
    points DOUBLE,
    percentage DOUBLE,
    passed BOOLEAN,
    notes TEXT,
    recorded_at TIMESTAMP,
    recorded_by_id BIGINT
);

CREATE TABLE IF NOT EXISTS course_run_enrollments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id BIGINT NOT NULL,
    course_run_id BIGINT NOT NULL,
    sequence INTEGER DEFAULT 1,
    enrolled_at TIMESTAMP,
    UNIQUE(user_id, course_run_id)
);

CREATE TABLE IF NOT EXISTS activity_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id BIGINT NOT NULL,
    course_id BIGINT NOT NULL,
    activity_type VARCHAR(255) NOT NULL,
    entity_type VARCHAR(255),
    entity_id BIGINT,
    created_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS learning_goal_progress (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id BIGINT NOT NULL,
    learning_goal_id BIGINT NOT NULL,
    UNIQUE(user_id, learning_goal_id)
);

CREATE TABLE IF NOT EXISTS unit_progress (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id BIGINT NOT NULL,
    unit_id BIGINT NOT NULL,
    started_at TIMESTAMP,
    finished_at TIMESTAMP,
    UNIQUE(user_id, unit_id)
);

CREATE TABLE IF NOT EXISTS course_access_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id BIGINT NOT NULL,
    course_id BIGINT NOT NULL,
    requested_at TIMESTAMP,
    status VARCHAR(255),
    UNIQUE(user_id, course_id)
);

-- Add new columns to existing tables (for verify.sh restored DB with old schema).
-- Each column is added individually because SQLite JDBC driver fails on multi-column ALTER TABLE.
ALTER TABLE course_runs ADD COLUMN semester VARCHAR(255);
ALTER TABLE course_runs ADD COLUMN study_program VARCHAR(255);
ALTER TABLE course_runs ADD COLUMN course_level VARCHAR(255);
ALTER TABLE course_runs ADD COLUMN instructor_id BIGINT;
ALTER TABLE course_runs ADD COLUMN status VARCHAR(9) DEFAULT 'ACTIVE';
ALTER TABLE test_results ADD COLUMN points DOUBLE;

-- Migrate existing runs: COMPLETED if end_date passed, ACTIVE otherwise.
UPDATE course_runs SET status = 'COMPLETED' WHERE end_date <= date('now') AND status != 'COMPLETED';
