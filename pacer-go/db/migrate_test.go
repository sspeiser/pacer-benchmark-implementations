package db

import (
	"database/sql"
	"fmt"
	"math"
	"testing"
)

// openTestDB opens a fresh temp SQLite database with the schema applied.
func openTestDB(t *testing.T) *sql.DB {
	t.Helper()
	dsn := fmt.Sprintf("file:%s?_pragma=foreign_keys(1)", t.TempDir()+"/test.db")
	database, err := sql.Open("sqlite", dsn)
	if err != nil {
		t.Fatalf("open test db: %v", err)
	}
	if _, err := database.Exec(schemaSQL); err != nil {
		t.Fatalf("apply schema: %v", err)
	}
	t.Cleanup(func() { database.Close() })
	return database
}

// seedLegacyTestResults creates old-shape test results (points column) for the
// given (points, running_number) pairs. A test with running_number 9 exists so
// the unknown-scale path is exercised.
func seedLegacyTestResults(t *testing.T, database *sql.DB, rows [][]any) {
	t.Helper()
	// The schema created by schemaSQL already uses the new score column, so for
	// this test we rebuild test_results in its legacy shape.
	if _, err := database.Exec(`DROP TABLE test_results`); err != nil {
		t.Fatalf("drop test_results: %v", err)
	}
	if _, err := database.Exec(`
		CREATE TABLE test_results (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id) ON DELETE CASCADE,
			attended INTEGER NOT NULL DEFAULT 0,
			points INTEGER,
			passed INTEGER,
			notes TEXT NOT NULL DEFAULT '',
			recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
			recorded_by_id INTEGER NOT NULL REFERENCES users(id)
		)`); err != nil {
		t.Fatalf("create legacy test_results: %v", err)
	}

	// One course run and one test date shared by every registration.
	if _, err := database.Exec(`
		INSERT INTO course_runs (course_id, title, start_date, end_date) VALUES (1, 'Run', '2026-01-01', '2026-03-31')`); err != nil {
		t.Fatalf("insert course run: %v", err)
	}
	var runID int64
	if err := database.QueryRow(`SELECT id FROM course_runs LIMIT 1`).Scan(&runID); err != nil {
		t.Fatalf("get run id: %v", err)
	}
	if _, err := database.Exec(`
		INSERT INTO test_dates (course_run_id, scheduled_at) VALUES (?, '2026-01-10 10:00:00')`, runID); err != nil {
		t.Fatalf("insert test date: %v", err)
	}
	var testDateID int64
	if err := database.QueryRow(`SELECT id FROM test_dates LIMIT 1`).Scan(&testDateID); err != nil {
		t.Fatalf("get test date id: %v", err)
	}

	// Units and tests for running numbers 1..9.
	testByNumber := make(map[int]int64)
	for n := 1; n <= 9; n++ {
		if _, err := database.Exec(`
			INSERT INTO units (course_id, running_number, title) VALUES (1, ?, ?)`, n, fmt.Sprintf("Unit %d", n)); err != nil {
			t.Fatalf("insert unit: %v", err)
		}
		var unitID int64
		if err := database.QueryRow(`SELECT id FROM units WHERE running_number = ?`, n).Scan(&unitID); err != nil {
			t.Fatalf("get unit id: %v", err)
		}
		if _, err := database.Exec(`
			INSERT INTO tests (course_id, running_number, title, after_unit_id) VALUES (1, ?, ?, ?)`,
			n, fmt.Sprintf("Test %d", n), unitID); err != nil {
			t.Fatalf("insert test: %v", err)
		}
		var testID int64
		if err := database.QueryRow(`SELECT id FROM tests WHERE running_number = ?`, n).Scan(&testID); err != nil {
			t.Fatalf("get test id: %v", err)
		}
		testByNumber[n] = testID
	}

	for i, row := range rows {
		runningNumber := row[1].(int)
		userID := int64(i + 2)

		if _, err := database.Exec(`
			INSERT INTO test_registrations (user_id, test_id, test_date_id) VALUES (?, ?, ?)`,
			userID, testByNumber[runningNumber], testDateID); err != nil {
			t.Fatalf("insert registration (userID=%d testID=%d testDateID=%d): %v", userID, testByNumber[runningNumber], testDateID, err)
		}
		var regID int64
		if err := database.QueryRow(`SELECT id FROM test_registrations WHERE user_id = ?`, userID).Scan(&regID); err != nil {
			t.Fatalf("get registration id: %v", err)
		}

		var points any
		if p, ok := row[0].(int); ok {
			points = p
		} else {
			points = nil
		}
		if _, err := database.Exec(`
			INSERT INTO test_results (test_registration_id, attended, points, recorded_by_id) VALUES (?, 1, ?, 1)`,
			regID, points); err != nil {
			t.Fatalf("insert test result: %v", err)
		}
	}
}

func TestMigrateTestResultsToPercentage(t *testing.T) {
	database := openTestDB(t)

	// Instructor (id 1) + one participant (id 2) + a user per seeded result.
	for i := 0; i < 10; i++ {
		if _, err := database.Exec(`
			INSERT INTO users (email, username, password) VALUES (?, ?, 'x')`,
			fmt.Sprintf("u%d@test.local", i), fmt.Sprintf("u%d", i)); err != nil {
			t.Fatalf("insert user: %v", err)
		}
	}
	if _, err := database.Exec(`
		INSERT INTO courses (title, slug) VALUES ('Course', 'course')`); err != nil {
		t.Fatalf("insert course: %v", err)
	}

	seedLegacyTestResults(t, database, [][]any{
		{45, 1}, // test 1, 45 pts -> 75
		{51, 2}, // test 2, 51 pts -> 85
		{24, 3}, // test 3, 24 pts -> 80
		{42, 4}, // test 4, 42 pts -> 70
		{57, 5}, // test 5, 57 pts -> 95
		{27, 6}, // test 6, 27 pts -> 90
		{100, 1}, // test 1, 100 pts -> 166.67 (outside 0-100, still converted)
		{nil, 2}, // null score stays null
		{30, 9},  // unknown test number -> left unconverted
	})

	if err := MigrateTestResultsToPercentage(database); err != nil {
		t.Fatalf("migration failed: %v", err)
	}

	// Verify the column was renamed.
	hasPoints, err := columnExists(database, "test_results", "points")
	if err != nil {
		t.Fatalf("columnExists: %v", err)
	}
	if hasPoints {
		t.Error("points column still present after migration")
	}

	type row struct {
		id    int64
		score *float64
	}
	rows, err := database.Query(`
		SELECT res.id, res.score, t.running_number
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		ORDER BY res.id`)
	if err != nil {
		t.Fatalf("query results: %v", err)
	}
	defer rows.Close()

	want := map[int64]struct {
		score      float64
		hasScore   bool
		runNumber int
	}{
		1: {75, true, 1},
		2: {85, true, 2},
		3: {80, true, 3},
		4: {70, true, 4},
		5: {95, true, 5},
		6: {90, true, 6},
		7: {100.0 / 60.0 * 100.0, true, 1},
		8: {0, false, 2}, // null stays null
		9: {30, true, 9}, // unknown test number: value unchanged
	}

	for rows.Next() {
		var id int64
		var score sql.NullFloat64
		var runNumber int
		if err := rows.Scan(&id, &score, &runNumber); err != nil {
			t.Fatalf("scan: %v", err)
		}
		w, ok := want[id]
		if !ok {
			t.Errorf("unexpected row id=%d", id)
			continue
		}
		if score.Valid != w.hasScore {
			t.Errorf("row %d: hasScore=%v, want %v", id, score.Valid, w.hasScore)
			continue
		}
		if score.Valid && math.Abs(score.Float64-w.score) > 1e-9 {
			t.Errorf("row %d: score=%v, want %v", id, score.Float64, w.score)
		}
		if runNumber != w.runNumber {
			t.Errorf("row %d: running_number=%d, want %d", id, runNumber, w.runNumber)
		}
	}
	if err := rows.Err(); err != nil {
		t.Fatalf("rows error: %v", err)
	}

	// Idempotency: running again is a no-op.
	if err := MigrateTestResultsToPercentage(database); err != nil {
		t.Fatalf("second migration failed: %v", err)
	}
}
