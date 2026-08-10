package db

import (
	"database/sql"
	"path/filepath"
	"testing"
)

func TestMigratePointsToPercent(t *testing.T) {
	path := filepath.Join(t.TempDir(), "old.db")

	old, err := sql.Open("sqlite", "file:"+path)
	if err != nil {
		t.Fatal(err)
	}
	stmts := []string{
		`CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE NOT NULL, username TEXT UNIQUE NOT NULL DEFAULT '', password TEXT NOT NULL)`,
		`CREATE TABLE courses (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, slug TEXT UNIQUE NOT NULL)`,
		`CREATE TABLE units (id INTEGER PRIMARY KEY AUTOINCREMENT, course_id INTEGER NOT NULL, running_number INTEGER NOT NULL, title TEXT NOT NULL)`,
		`CREATE TABLE tests (id INTEGER PRIMARY KEY AUTOINCREMENT, course_id INTEGER NOT NULL, running_number INTEGER NOT NULL, title TEXT NOT NULL, after_unit_id INTEGER NOT NULL)`,
		`CREATE TABLE course_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, course_id INTEGER NOT NULL, title TEXT NOT NULL, start_date TEXT NOT NULL, end_date TEXT NOT NULL)`,
		`CREATE TABLE test_dates (id INTEGER PRIMARY KEY AUTOINCREMENT, course_run_id INTEGER NOT NULL, scheduled_at DATETIME NOT NULL)`,
		`CREATE TABLE test_registrations (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, test_id INTEGER NOT NULL, test_date_id INTEGER NOT NULL, registered_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP)`,
		`CREATE TABLE test_results (id INTEGER PRIMARY KEY AUTOINCREMENT, test_registration_id INTEGER NOT NULL UNIQUE, attended INTEGER NOT NULL DEFAULT 0, points INTEGER, passed INTEGER, notes TEXT NOT NULL DEFAULT '', recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, recorded_by_id INTEGER NOT NULL)`,
		`INSERT INTO users (id, email, username, password) VALUES (1, 'a@b.c', 'a', 'x')`,
		`INSERT INTO courses (id, title, slug) VALUES (1, 'C', 'c')`,
		`INSERT INTO units (id, course_id, running_number, title) VALUES (1, 1, 1, 'U')`,
		`INSERT INTO tests (id, course_id, running_number, title, after_unit_id) VALUES (1, 1, 1, 'T1', 1), (2, 1, 3, 'T3', 1), (3, 1, 7, 'T7', 1)`,
		`INSERT INTO course_runs (id, course_id, title, start_date, end_date) VALUES (1, 1, 'R', '2026-01-01', '2026-03-31')`,
		`INSERT INTO test_dates (id, course_run_id, scheduled_at) VALUES (1, 1, '2026-02-01 10:00:00')`,
		`INSERT INTO test_registrations (id, user_id, test_id, test_date_id) VALUES (1, 1, 1, 1), (2, 1, 2, 1), (3, 1, 3, 1)`,
		`INSERT INTO test_results (test_registration_id, attended, points, recorded_by_id) VALUES (1, 1, 45, 1), (2, 1, 24, 1), (3, 1, 50, 1)`,
	}
	for _, s := range stmts {
		if _, err := old.Exec(s); err != nil {
			t.Fatalf("%s: %v", s, err)
		}
	}
	old.Close()

	for run := 0; run < 2; run++ {
		database, err := Open(path)
		if err != nil {
			t.Fatalf("run %d: %v", run, err)
		}
		checks := map[int64]*float64{1: ptr(75.0), 2: ptr(80.0), 3: ptr(50.0)}
		for regID, want := range checks {
			var got *float64
			if err := database.QueryRow(`SELECT score_percent FROM test_results WHERE test_registration_id = ?`, regID).Scan(&got); err != nil {
				t.Fatalf("run %d reg %d: %v", run, regID, err)
			}
			if got == nil || *got != *want {
				t.Errorf("run %d reg %d: got %v, want %v", run, regID, got, *want)
			}
		}
		database.Close()
	}
}

func ptr(f float64) *float64 { return &f }
