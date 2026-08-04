package db

import (
	"database/sql"
	_ "embed"
	"fmt"
	"log"

	_ "modernc.org/sqlite"
)

//go:embed schema.sql
var schemaSQL string

var DB *sql.DB

// Open initializes the SQLite database connection with pragmas and schema.
// It also runs any pending migrations before applying the standard schema.
func Open(path string) (*sql.DB, error) {
	// Pragmas are passed via the DSN so that every pooled connection gets
	// them applied, not just the first one. A pool size of 1 previously
	// self-deadlocked whenever a handler issued a query while an outer
	// *sql.Rows from an earlier query was still open.
	dsn := fmt.Sprintf("file:%s?_pragma=journal_mode(WAL)&_pragma=foreign_keys(1)&_pragma=busy_timeout(5000)", path)
	database, err := sql.Open("sqlite", dsn)
	if err != nil {
		return nil, fmt.Errorf("open db: %w", err)
	}

	// Run migrations before applying standard schema
	if err := migrate(database); err != nil {
		return nil, fmt.Errorf("migration: %w", err)
	}

	// Apply schema
	if _, err := database.Exec(schemaSQL); err != nil {
		return nil, fmt.Errorf("apply schema: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migrate runs data migrations. Currently handles converting test_result
// points → percentage on a per-test-scale basis.
func migrate(database *sql.DB) error {
	// Check if the old 'points' column exists (migration needed)
	var count int
	err := database.QueryRow(`
		SELECT COUNT(*) FROM sqlite_schema
		WHERE type = 'table'
		  AND name = 'test_results'
		  AND sql LIKE '%points INTEGER%'
	`).Scan(&count)
	if err != nil {
		return fmt.Errorf("check migration: %w", err)
	}
	// points column is gone -> already migrated
	if count == 0 {
		log.Println("Migration check: test_results.points already converted to percentage.")
		return nil
	}

	// Perform the one-time migration from points → percentage
	log.Println("Running migration: converting test_results.points -> percentage")

	// Step 1: Create a new table with percentage REAL instead of points INTEGER
	_, err = database.Exec(`
		CREATE TABLE test_results_new (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id) ON DELETE CASCADE,
			attended INTEGER NOT NULL DEFAULT 0,
			percentage REAL,
			passed INTEGER,
			notes TEXT NOT NULL DEFAULT '',
			recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
			recorded_by_id INTEGER NOT NULL REFERENCES users(id)
		)
	`)
	if err != nil {
		return fmt.Errorf("create test_results_new: %w", err)
	}

	// Step 2: Migrate data, converting points to percentage using per-test divisors.
	// Divisors: tests with running_number 1,2,4,5 -> 60; running_number 3,6 -> 30.
	// Null scores stay null. Out-of-range results and unknown test numbers are
	// stored as-is (not clamped) and surfaced in a warning.
	_, err = database.Exec(`
		INSERT INTO test_results_new (id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id)
		SELECT
			r.id,
			r.test_registration_id,
			r.attended,
			CASE
				WHEN r.points IS NULL THEN NULL
				WHEN t.running_number IN (1, 2, 4, 5) THEN CAST(r.points AS REAL) / 60.0 * 100.0
				WHEN t.running_number = 3 OR t.running_number = 6 THEN CAST(r.points AS REAL) / 30.0 * 100.0
				ELSE CAST(r.points AS REAL)
			END,
			r.passed,
			r.notes,
			r.recorded_at,
			r.recorded_by_id
		FROM test_results r
		JOIN test_registrations reg ON reg.id = r.test_registration_id
		JOIN tests t ON t.id = reg.test_id
	`)
	if err != nil {
		return fmt.Errorf("migrate data: %w", err)
	}

	// Step 3: Surface warnings for rows that couldn't be cleanly converted.
	// Check for test results where running_number is outside 1-6.
	warnRows, err := database.Query(`
		SELECT r.id, t.running_number,
			CASE
				WHEN t.running_number IN (1,2,4,5)
				THEN CAST(r.points AS REAL) / 60.0 * 100.0
				WHEN t.running_number = 3 OR t.running_number = 6
				THEN CAST(r.points AS REAL) / 30.0 * 100.0
				ELSE NULL
			END,
			r.points
		FROM test_results r
		JOIN test_registrations reg ON reg.id = r.test_registration_id
		JOIN tests t ON t.id = reg.test_id
		WHERE r.points IS NOT NULL AND t.running_number NOT IN (1,2,3,4,5,6)
	`)
	if err == nil {
		for warnRows.Next() {
			var resID int64
			var rn int
			var pct sql.NullFloat64
			var pts sql.NullInt64
			warnRows.Scan(&resID, &rn, &pct, &pts)
			log.Printf("MIGRATION WARNING: test_result id=%d has running_number=%d (outside 1-6), score unconverted (points=%v)",
				resID, rn, pts.Int64)
		}
		warnRows.Close()
	}

	// Check for converted values outside 0-100.
	oobRows, err := database.Query(`
		SELECT r.id, t.running_number,
			CASE
				WHEN t.running_number IN (1,2,4,5)
				THEN CAST(r.points AS REAL) / 60.0 * 100.0
				WHEN t.running_number = 3 OR t.running_number = 6
				THEN CAST(r.points AS REAL) / 30.0 * 100.0
				ELSE NULL
			END,
			r.points
		FROM test_results r
		JOIN test_registrations reg ON reg.id = r.test_registration_id
		JOIN tests t ON t.id = reg.test_id
		WHERE r.points IS NOT NULL
		  AND t.running_number IN (1,2,3,4,5,6)
		  AND (
				(t.running_number IN (1,2,4,5) AND CAST(r.points AS REAL) / 60.0 * 100.0 > 100)
				OR (t.running_number IN (3,6) AND CAST(r.points AS REAL) / 30.0 * 100.0 > 100)
				OR (CAST(r.points AS REAL) < 0)
			)
	`)
	if err == nil {
		for oobRows.Next() {
			var resID int64
			var rn int
			var pct sql.NullFloat64
			var pts sql.NullInt64
			oobRows.Scan(&resID, &rn, &pct, &pts)
			log.Printf("MIGRATION WARNING: test_result id=%d converted to %.2f%% (outside 0-100), score not clamped (points=%v)",
				resID, pct.Float64, pts.Int64)
		}
		oobRows.Close()
	}

	// Step 4: Drop old table and rename new one
	_, err = database.Exec("DROP TABLE test_results")
	if err != nil {
		return fmt.Errorf("drop old test_results: %w", err)
	}
	_, err = database.Exec("ALTER TABLE test_results_new RENAME TO test_results")
	if err != nil {
		return fmt.Errorf("rename test_results_new: %w", err)
	}

	log.Println("Migration complete: points -> percentage conversion done.")
	return nil
}
