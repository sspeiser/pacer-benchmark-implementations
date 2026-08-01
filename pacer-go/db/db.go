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

	// Run migrations before applying schema
	if err := migrate(database); err != nil {
		return nil, fmt.Errorf("migrate: %w", err)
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

// migrate converts test_results.points (INTEGER) → percentage (REAL).
// Idempotent: safe to run on a fresh or already-migrated database.
func migrate(database *sql.DB) error {
	// Check if test_results table exists and has a "points" column (old schema).
	rows, err := database.Query("PRAGMA table_info(test_results)")
	if err != nil {
		// Table doesn't exist yet; nothing to migrate.
		return nil
	}
	defer rows.Close()

	hasPoints := false
	hasPercentage := false
	for rows.Next() {
		var cid int
		var name, ctype string
		var notnull, pk int
		var dfltValue sql.NullString
		err := rows.Scan(&cid, &name, &ctype, &notnull, &dfltValue, &pk)
		if err != nil {
			return fmt.Errorf("scan pragma: %w", err)
		}
		if name == "points" {
			hasPoints = true
		}
		if name == "percentage" {
			hasPercentage = true
		}
	}
	if err := rows.Err(); err != nil {
		return fmt.Errorf("iterate pragma: %w", err)
	}

	// Nothing to do if already migrated or fresh.
	if !hasPoints || hasPercentage {
		return nil
	}

	log.Println("Migrating test_results: points → percentage")

	// Divisor map: test running_number → max points scale.
	// Tests 1,2,4,5 out of 60; tests 3,6 out of 30.
	divisorMap := map[int]float64{
		1: 60,
		2: 60,
		3: 30,
		4: 60,
		5: 60,
		6: 30,
	}

	// Read all existing test results that have a non-null points value.
	results, err := database.Query(`
		SELECT tr.id, tr.test_registration_id, tr.attended, tr.points, tr.passed,
		       tr.notes, tr.recorded_at, tr.recorded_by_id,
		       t.running_number
		FROM test_results tr
		JOIN test_registrations tre ON tre.id = tr.test_registration_id
		JOIN tests t ON t.id = tre.test_id
		WHERE tr.points IS NOT NULL`)
	if err != nil {
		return fmt.Errorf("query results: %w", err)
	}
	defer results.Close()

	type row struct {
		id             int64
		regID          int64
		attended       bool
		points         int
		passed         sql.NullInt64
		notes          string
		recordedAt     string
		recordedByID   int64
		runningNumber  int
	}

	var rows2 []row
	for results.Next() {
		var r row
		err := results.Scan(&r.id, &r.regID, &r.attended, &r.points, &r.passed,
			&r.notes, &r.recordedAt, &r.recordedByID, &r.runningNumber)
		if err != nil {
			return fmt.Errorf("scan result row: %w", err)
		}
		rows2 = append(rows2, r)
	}
	if err := results.Err(); err != nil {
		return fmt.Errorf("iterate results: %w", err)
	}

	// Convert points to percentage using the divisor map.
	var warnings []string
	for i, r := range rows2 {
		div, ok := divisorMap[r.runningNumber]
		if !ok {
			warnings = append(warnings, fmt.Sprintf(
				"test_result id=%d (registration %d): test running_number=%d has no known scale — left unconverted",
				r.id, r.regID, r.runningNumber))
			rows2[i].points = 0 // mark for NULL below; we'll set percentage to nil
			rows2[i].runningNumber = -1 // sentinel: no divisor
			continue
		}
		pct := float64(r.points) / div * 100.0
		if pct < 0 || pct > 100 {
			warnings = append(warnings, fmt.Sprintf(
				"test_result id=%d (registration %d): converted percentage %.2f is outside 0-100 — data quality issue",
				r.id, r.regID, pct))
			// Still store it (don't clamp).
		}
		rows2[i].points = int(pct * 100) // encode float64 as integer*100 to pass through
		// We'll decode later; use a separate field.
	}

	// Print warnings.
	for _, w := range warnings {
		log.Printf("MIGRATION WARNING: %s", w)
	}

	// Collect IDs of rows that should stay NULL (no divisor known).
	nullIDs := make(map[int64]bool)
	for _, r := range rows2 {
		if r.runningNumber == -1 {
			nullIDs[r.id] = true
		}
	}

	// Build new table. We must do this because SQLite doesn't support ALTER COLUMN RENAME.
	// Disable foreign key checks temporarily for the rebuild.
	database.Exec("PRAGMA foreign_keys = OFF")

	// Create new table with percentage column.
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
		)`)
	if err != nil {
		database.Exec("PRAGMA foreign_keys = ON")
		return fmt.Errorf("create new table: %w", err)
	}

	// Build running_number → divisor map inline in SQL via a CASE expression.
	// This approach reads all test_results rows (including those with NULL points)
	// and converts in SQL where possible, leaving NULL where the divisor is unknown.
	_, err = database.Exec(`
		INSERT INTO test_results_new (id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id)
		SELECT
			tr.id, tr.test_registration_id, tr.attended,
			CASE
				WHEN tr.points IS NULL THEN NULL
				WHEN t.running_number NOT IN (1, 2, 3, 4, 5, 6) THEN NULL
				WHEN t.running_number IN (1, 2, 4, 5) THEN CAST(tr.points AS REAL) / 60.0 * 100.0
				WHEN t.running_number IN (3, 6) THEN CAST(tr.points AS REAL) / 30.0 * 100.0
				ELSE NULL
			END,
			tr.passed, tr.notes, tr.recorded_at, tr.recorded_by_id
		FROM test_results tr
		JOIN test_registrations tre ON tre.id = tr.test_registration_id
		JOIN tests t ON t.id = tre.test_id`)
	if err != nil {
		database.Exec("DROP TABLE IF EXISTS test_results_new")
		database.Exec("PRAGMA foreign_keys = ON")
		return fmt.Errorf("migrate rows: %w", err)
	}

	// Also handle test_results that DON'T have a matching registration (edge case).
	_, err = database.Exec(`
		INSERT INTO test_results_new (id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id)
		SELECT tr.id, tr.test_registration_id, tr.attended, NULL, tr.passed, tr.notes, tr.recorded_at, tr.recorded_by_id
		FROM test_results tr
		LEFT JOIN test_registrations tre ON tre.id = tr.test_registration_id
		WHERE tre.id IS NULL`)
	if err != nil {
		database.Exec("DROP TABLE IF EXISTS test_results_new")
		database.Exec("PRAGMA foreign_keys = ON")
		return fmt.Errorf("migrate orphan rows: %w", err)
	}

	// Swap tables.
	database.Exec("DROP TABLE test_results")
	_, err = database.Exec("ALTER TABLE test_results_new RENAME TO test_results")
	if err != nil {
		database.Exec("PRAGMA foreign_keys = ON")
		return fmt.Errorf("rename table: %w", err)
	}

	database.Exec("PRAGMA foreign_keys = ON")

	// Count converted rows for log.
	var count int
	database.QueryRow("SELECT COUNT(*) FROM test_results WHERE percentage IS NOT NULL").Scan(&count)
	log.Printf("Migration complete: %d test results converted to percentage", count)
	if len(warnings) > 0 {
		log.Printf("Migration warnings: %d (see above)", len(warnings))
	}

	return nil
}
