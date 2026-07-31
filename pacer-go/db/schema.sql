CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT UNIQUE NOT NULL,
  username TEXT UNIQUE NOT NULL DEFAULT '',
  password TEXT NOT NULL,
  first_name TEXT NOT NULL DEFAULT '',
  last_name TEXT NOT NULL DEFAULT '',
  is_staff INTEGER NOT NULL DEFAULT 0,
  is_superuser INTEGER NOT NULL DEFAULT 0,
  is_active INTEGER NOT NULL DEFAULT 1,
  date_joined DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS courses (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  slug TEXT UNIQUE NOT NULL,
  sprint_course_runs INTEGER NOT NULL DEFAULT 1,
  normal_course_runs INTEGER NOT NULL DEFAULT 2,
  marathon_course_runs INTEGER NOT NULL DEFAULT 3,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS course_users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
  is_participant INTEGER NOT NULL DEFAULT 0,
  is_instructor INTEGER NOT NULL DEFAULT 0,
  pace TEXT NOT NULL DEFAULT 'normal',
  granted_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(user_id, course_id)
);

CREATE TABLE IF NOT EXISTS course_access_requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
  requested_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(user_id, course_id)
);

CREATE TABLE IF NOT EXISTS units (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
  running_number INTEGER NOT NULL,
  title TEXT NOT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(course_id, running_number)
);

CREATE TABLE IF NOT EXISTS learning_goals (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  unit_id INTEGER NOT NULL REFERENCES units(id) ON DELETE CASCADE,
  description TEXT NOT NULL,
  display_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS materials (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  unit_id INTEGER NOT NULL REFERENCES units(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  link TEXT NOT NULL DEFAULT '',
  category TEXT NOT NULL DEFAULT 'REQUIRED',
  material_type TEXT NOT NULL DEFAULT 'OTHER',
  skill_level TEXT NOT NULL DEFAULT 'BASIC',
  display_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS tests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
  running_number INTEGER NOT NULL,
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  after_unit_id INTEGER NOT NULL REFERENCES units(id) ON DELETE RESTRICT,
  UNIQUE(course_id, running_number)
);

CREATE TABLE IF NOT EXISTS course_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
  title TEXT NOT NULL DEFAULT '',
  start_date TEXT NOT NULL DEFAULT '1900-01-01',
  end_date TEXT NOT NULL DEFAULT '2099-12-31',
  weeks INTEGER NOT NULL DEFAULT 12,
  excluded_weeks TEXT NOT NULL DEFAULT '[]' COMMENT 'JSON array of week numbers to omit from scheduling (1-indexed)',
  test_date_count INTEGER NOT NULL DEFAULT 6,
  enrollment_open INTEGER NOT NULL DEFAULT 0,

  -- Identity columns for addressable course runs
  semester TEXT,           -- e.g., "2026-WS" or null/"" for Demo without format rule
  study_program TEXT,      -- BIF, BWI (extensible)
  course_level TEXT,       -- PRO-1, PRO-2 (extensible)

  -- Instructor assignment; NULL if not yet assigned
  instructor_id INTEGER REFERENCES users(id),

  -- Status: active, completed, demo (lowercase for internal storage)
  status TEXT NOT NULL DEFAULT 'active',

  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS course_run_enrollments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  course_run_id INTEGER NOT NULL REFERENCES course_runs(id) ON DELETE CASCADE,
  sequence INTEGER NOT NULL DEFAULT 1,
  enrolled_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(user_id, course_run_id)
);

CREATE TABLE IF NOT EXISTS test_dates (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  course_run_id INTEGER NOT NULL REFERENCES course_runs(id) ON DELETE CASCADE,
  scheduled_at DATETIME NOT NULL,
  registration_deadline DATETIME
);

CREATE INDEX idx_test_dates_course_run_scheduled
ON test_dates(course_run_id, scheduled_at DESC);

CREATE TABLE IF NOT EXISTS unit_progress (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  unit_id INTEGER NOT NULL REFERENCES units(id) ON DELETE CASCADE,
  started_at DATETIME,
  finished_at DATETIME,
  UNIQUE(user_id, unit_id)
);

CREATE TABLE IF NOT EXISTS learning_goal_progress (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  learning_goal_id INTEGER NOT NULL REFERENCES learning_goals(id) ON DELETE CASCADE,
  achieved_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(user_id, learning_goal_id)
);

CREATE TABLE IF NOT EXISTS test_registrations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  test_id INTEGER NOT NULL REFERENCES tests(id) ON DELETE CASCADE,
  test_date_id INTEGER NOT NULL REFERENCES test_dates(id) ON DELETE CASCADE,
  registered_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(user_id, test_id, test_date_id)
);

CREATE TABLE IF NOT EXISTS test_results (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id) ON DELETE CASCADE,
  attended INTEGER NOT NULL DEFAULT 0,
  percentage REAL CHECK(percentage IS NULL OR percentage >= 0 AND percentage <= 100),
  passed INTEGER CHECK(passed IS NULL OR passed IN (0, 1)),
  notes TEXT NOT NULL DEFAULT '',
  recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  recorded_by_id INTEGER NOT NULL REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS activity_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
  activity_type TEXT NOT NULL DEFAULT 'enrollment',
  entity_type TEXT NOT NULL DEFAULT '',
  entity_id INTEGER,
  metadata TEXT,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS privacy_consents (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
  consent_given_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  policy_version TEXT NOT NULL DEFAULT '2026-03-v1',
  ip_address TEXT
);
