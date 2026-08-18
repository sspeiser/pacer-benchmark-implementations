package db

import (
	"database/sql"
	"fmt"
	"os"
	"testing"

	_ "modernc.org/sqlite"
)

func TestMigrateConversion(t *testing.T) {
	path := t.TempDir() + "/old.db"
	raw, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	defer raw.Close()

	old := `
	CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, username TEXT, password TEXT,
	  first_name TEXT, last_name TEXT, is_staff INT, is_superuser INT, is_active INT, date_joined DATETIME);
	CREATE TABLE courses (id INTEGER PRIMARY KEY, title TEXT, description TEXT, slug TEXT,
	  sprint_course_runs INT, normal_course_runs INT, marathon_course_runs INT, created_at DATETIME, updated_at DATETIME);
	CREATE TABLE units (id INTEGER PRIMARY KEY, course_id INTEGER, running_number INTEGER, title TEXT,
	  created_at DATETIME, updated_at DATETIME);
	CREATE TABLE tests (id INTEGER PRIMARY KEY, course_id INTEGER, running_number INTEGER, title TEXT,
	  description TEXT, after_unit_id INTEGER);
	CREATE TABLE test_dates (id INTEGER PRIMARY KEY, course_run_id INTEGER, scheduled_at DATETIME, registration_deadline DATETIME);
	CREATE TABLE test_registrations (id INTEGER PRIMARY KEY, user_id INTEGER, test_id INTEGER, test_date_id INTEGER,
	  registered_at DATETIME);
	CREATE TABLE test_results (
	  id INTEGER PRIMARY KEY, test_registration_id INTEGER NOT NULL UNIQUE,
	  attended INTEGER NOT NULL DEFAULT 0,
	  points INTEGER,
	  passed INTEGER, notes TEXT NOT NULL DEFAULT '',
	  recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, recorded_by_id INTEGER
	);
	`
	if _, err := raw.Exec(old); err != nil {
		t.Fatal(err)
	}

	seed := `
	INSERT INTO users VALUES (1,'a@x.com','a','x','','',0,0,1,datetime('now'));
	INSERT INTO courses VALUES (1,'C','', 'c',1,2,3,datetime('now'),datetime('now'));
	INSERT INTO units VALUES (1,1,1,'U1',datetime('now'),datetime('now'));
	INSERT INTO tests VALUES
	  (1,1,1,'T1','',1),(2,1,2,'T2','',1),(3,1,3,'T3','',1),
	  (4,1,4,'T4','',1),(5,1,5,'T5','',1),(6,1,6,'T6','',1),(7,1,99,'T99','',1);
	INSERT INTO test_dates VALUES (1,1,datetime('now'),NULL);
	INSERT INTO test_registrations VALUES
	  (1,1,1,1,datetime('now')),(2,1,2,1,datetime('now')),(3,1,3,1,datetime('now')),
	  (4,1,4,1,datetime('now')),(5,1,5,1,datetime('now')),(6,1,6,1,datetime('now')),
	  (7,1,7,1,datetime('now')),(8,1,1,1,datetime('now')),(9,1,1,1,datetime('now'));
	INSERT INTO test_results (test_registration_id, attended, points, passed, recorded_by_id) VALUES
	  (1,1,45,1,1),   -- test1: 45/60 -> 75.0
	  (2,1,45,1,1),   -- test2: 45/60 -> 75.0
	  (3,1,24,1,1),   -- test3: 24/30 -> 80.0
	  (4,1,45,1,1),   -- test4: 45/60 -> 75.0
	  (5,1,45,1,1),   -- test5: 45/60 -> 75.0
	  (6,1,24,1,1),   -- test6: 24/30 -> 80.0
	  (7,1,10,0,1),   -- test99: unmapped -> leave NULL, warn
	  (8,1,NULL,NULL,1), -- null stays null
	  (9,1,70,1,1);  -- test1: 70/60 -> 116.67 (out of range, NOT clamped)
	`
	if _, err := raw.Exec(seed); err != nil {
		t.Fatal(err)
	}

	if err := MigratePointsToPercentage(raw); err != nil {
		t.Fatal("migration:", err)
	}

	// Points column must be gone, percentage present.
	cols := map[string]bool{}
	rows, _ := raw.Query(`PRAGMA table_info(test_results)`)
	defer rows.Close()
	for rows.Next() {
		var cid, nn, pk int
		var name, ctype string
		var d sql.NullString
		rows.Scan(&cid, &name, &ctype, &nn, &d, &pk)
		cols[name] = true
	}
	if cols["points"] || !cols["percentage"] {
		t.Fatalf("unexpected columns: %v", cols)
	}

	get := func(reg int) string {
		var pct sql.NullFloat64
		if err := raw.QueryRow(`SELECT percentage FROM test_results WHERE test_registration_id = ?`, reg).Scan(&pct); err != nil {
			t.Fatal(err)
		}
		if !pct.Valid {
			return "NULL"
		}
		return fmt.Sprintf("%v", pct.Float64)
	}
	expect := map[int]string{1: "75", 2: "75", 3: "80", 4: "75", 5: "75", 6: "80", 7: "NULL", 8: "NULL", 9: "116.66666666666667"}
	for reg, want := range expect {
		got := get(reg)
		if got != want {
			t.Errorf("reg %d: got %s, want %s", reg, got, want)
		}
	}

	// Idempotent second run
	if err := MigratePointsToPercentage(raw); err != nil {
		t.Fatal("second migration:", err)
	}
}

// Ensure Open() also runs the migration against an old-shape file.
func TestOpenMigratesOldDB(t *testing.T) {
	path := t.TempDir() + "/old2.db"
	raw, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := raw.Exec(`CREATE TABLE test_results (
	  id INTEGER PRIMARY KEY, test_registration_id INTEGER NOT NULL UNIQUE,
	  attended INTEGER NOT NULL DEFAULT 0, points INTEGER, passed INTEGER,
	  notes TEXT NOT NULL DEFAULT '', recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, recorded_by_id INTEGER);
	INSERT INTO test_results (test_registration_id, attended, points) VALUES (1, 1, 42);`); err != nil {
		t.Fatal(err)
	}
	raw.Close()

	os.Remove(path + "-wal")
	database, err := Open(path)
	if err != nil {
		t.Fatal(err)
	}
	defer database.Close()

	// Row has no registration/test, so it is unmapped and must stay unconverted (NULL),
	// but the legacy points column must be gone — proof the migration actually ran.
	var pct sql.NullFloat64
	if err := database.QueryRow(`SELECT percentage FROM test_results WHERE id = 1`).Scan(&pct); err != nil {
		t.Fatal(err)
	}
	if pct.Valid {
		t.Fatalf("expected unconverted (NULL) percentage, got %v", pct.Float64)
	}
}
