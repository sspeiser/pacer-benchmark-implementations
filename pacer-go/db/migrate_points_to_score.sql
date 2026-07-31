-- Migration: Convert test_results.points (INTEGER) to test_results.score (REAL, percentage 0-100)
-- Foreign keys are disabled/re-enabled within this script.
-- Must be run as a single transaction via db.Exec().

PRAGMA foreign_keys = OFF;

CREATE TABLE test_results_new (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  test_registration_id INTEGER NOT NULL UNIQUE,
  attended INTEGER NOT NULL DEFAULT 0,
  score REAL,
  passed INTEGER,
  notes TEXT NOT NULL DEFAULT '',
  recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  recorded_by_id INTEGER
);

INSERT INTO test_results_new (id, test_registration_id, attended, score, passed, notes, recorded_at, recorded_by_id)
SELECT
  tr.id,
  tr.test_registration_id,
  tr.attended,
  CASE
    WHEN tr.points IS NULL THEN NULL
    WHEN t.running_number IN (1, 2, 4, 5) THEN CAST(tr.points AS REAL) / 60.0 * 100.0
    WHEN t.running_number IN (3, 6) THEN CAST(tr.points AS REAL) / 30.0 * 100.0
    ELSE NULL
  END,
  tr.passed,
  tr.notes,
  tr.recorded_at,
  tr.recorded_by_id
FROM test_results tr
JOIN test_registrations reg ON reg.id = tr.test_registration_id
JOIN tests t ON t.id = reg.test_id;

DROP TABLE test_results;

ALTER TABLE test_results_new RENAME TO test_results;

PRAGMA foreign_keys = ON;
