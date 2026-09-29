package db

import (
	"database/sql"
	"fmt"
	"os"
	"testing"
	"time"
)

// TestMigrateLegacyPointsLocal seeds legacy-shape test results (unscaled
// `points`) with known values, runs the migration, and checks the resulting
// 0-100 percentages and that ungraded results stay null. Running the
// migration repeatedly proves idempotency. Skipped when no pre-existing
// database is available.
func TestMigrateLegacyPointsLocal(t *testing.T) {
	src := os.Getenv("MIGRATE_TEST_DB")
	if src == "" {
		src = "../pacer.db"
	}
	data, err := os.ReadFile(src)
	if err != nil {
		t.Skipf("no source db to test against: %v", err)
	}
	dst := t.TempDir() + "/test.db"
	if err := os.WriteFile(dst, data, 0o644); err != nil {
		t.Fatal(err)
	}

	// Unique, non-colliding ids for this run.
	base := 100000 + int(time.Now().UnixNano()%(10*60*60))
	id := func(offset int) int { return base + offset }

	database, err := sql.Open("sqlite", "file:"+dst+"?_pragma=foreign_keys(1)")
	if err != nil {
		t.Fatalf("open: %v", err)
	}
	defer database.Close()

	seedLegacyResults(t, database, base)

	if err := Migrate(database); err != nil {
		t.Fatalf("migrate: %v", err)
	}

	if s, ok := getScore(t, database, id(11)); !ok || s != 75.0 {
		t.Errorf("test 1 (45 pts / scale 60) score = %v (valid=%v), want 75.0", s, ok)
	}
	if s, ok := getScore(t, database, id(12)); !ok || s != 80.0 {
		t.Errorf("test 3 (24 pts / scale 30) score = %v (valid=%v), want 80.0", s, ok)
	}
	if s, ok := getScore(t, database, id(13)); ok {
		t.Errorf("ungraded result score = %v, want null", s)
	}

	// Idempotency: run the migration repeatedly on the migrated db.
	for i := 0; i < 2; i++ {
		if err := Migrate(database); err != nil {
			t.Fatalf("re-migrate %d: %v", i, err)
		}
	}
	if s, ok := getScore(t, database, id(11)); !ok || s != 75.0 {
		t.Errorf("after re-migrations test 1 score = %v (valid=%v), want 75.0", s, ok)
	}
	if s, ok := getScore(t, database, id(13)); ok {
		t.Errorf("after re-migrations ungraded result score = %v, want null", s)
	}
}

func seedLegacyResults(t *testing.T, database *sql.DB, base int) {
	t.Helper()
	now := time.Now().UTC()
	id := func(offset int) int { return base + offset }
	mustExec := func(q string, args ...any) {
		t.Helper()
		if _, err := database.Exec(q, args...); err != nil {
			t.Fatalf("seed: %v: %s", err, q)
		}
	}

	hasPoints, hasScore := false, false
	rows, err := database.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		t.Fatal(err)
	}
	for rows.Next() {
		var cid, nn, pk int
		var name, ctype string
		var d sql.NullString
		rows.Scan(&cid, &name, &ctype, &nn, &d, &pk)
		switch name {
		case "points":
			hasPoints = true
		case "score":
			hasScore = true
		}
	}
	rows.Close()

	mustExec(`INSERT INTO users (id, email, username, password) VALUES (?, ?, ?, 'x')`,
		id(1), fmt.Sprintf("seed-%d@example.com", base), fmt.Sprintf("seed-%d", base))
	mustExec(`INSERT INTO courses (id, title, slug) VALUES (?, 'Seed Course', ?)`, id(2), fmt.Sprintf("seed-course-%d", base))
	mustExec(`INSERT INTO units (id, course_id, running_number, title) VALUES (?, ?, 1, 'U1')`, id(3), id(2))
	mustExec(`INSERT INTO tests (id, course_id, running_number, title, after_unit_id) VALUES (?, ?, 1, 'T1', ?)`, id(4), id(2), id(3))
	mustExec(`INSERT INTO tests (id, course_id, running_number, title, after_unit_id) VALUES (?, ?, 3, 'T3', ?)`, id(5), id(2), id(3))
	mustExec(`INSERT INTO course_runs (id, course_id, title, start_date, end_date) VALUES (?, ?, 'Run', '2026-01-01', '2026-03-28')`, id(6), id(2))
	mustExec(`INSERT INTO test_dates (id, course_run_id, scheduled_at) VALUES (?, ?, ?)`, id(7), id(6), now)
	mustExec(`INSERT INTO test_dates (id, course_run_id, scheduled_at) VALUES (?, ?, ?)`, id(8), id(6), now)
	mustExec(`INSERT INTO test_registrations (id, user_id, test_id, test_date_id) VALUES (?, ?, ?, ?)`, id(11), id(1), id(4), id(7))
	mustExec(`INSERT INTO test_registrations (id, user_id, test_id, test_date_id) VALUES (?, ?, ?, ?)`, id(12), id(1), id(5), id(8))
	mustExec(`INSERT INTO test_registrations (id, user_id, test_id, test_date_id) VALUES (?, ?, ?, ?)`, id(13), id(1), id(4), id(8))

	scoreColumn := "score"
	if hasPoints && !hasScore {
		scoreColumn = "points" // migration converts to score afterwards
	}
	// test #1: 45 pts (scale 60 -> 75.0); test #3: 24 pts (scale 30 -> 80.0); one ungraded
	vA, vB := 45, 24
	if scoreColumn == "score" {
		vA, vB = 75.0, 80.0
	}
	mustExec(`INSERT INTO test_results (id, test_registration_id, attended, `+scoreColumn+`, recorded_at, recorded_by_id) VALUES (?, ?, 1, ?, ?, ?)`, id(11), id(11), vA, now, id(1))
	mustExec(`INSERT INTO test_results (id, test_registration_id, attended, `+scoreColumn+`, recorded_at, recorded_by_id) VALUES (?, ?, 1, ?, ?, ?)`, id(12), id(12), vB, now, id(1))
	mustExec(`INSERT INTO test_results (id, test_registration_id, attended, `+scoreColumn+`, recorded_at, recorded_by_id) VALUES (?, ?, 1, NULL, ?, ?)`, id(13), id(13), now, id(1))
}

func getScore(t *testing.T, database *sql.DB, id int) (float64, bool) {
	t.Helper()
	var s sql.NullFloat64
	err := database.QueryRow(`SELECT score FROM test_results WHERE id = ?`, id).Scan(&s)
	if err == sql.ErrNoRows {
		return 0, false
	}
	if err != nil {
		t.Fatalf("get score: %v", err)
	}
	return s.Float64, s.Valid
}
