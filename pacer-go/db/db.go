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

	// Apply schema
	if _, err := database.Exec(schemaSQL); err != nil {
		return nil, fmt.Errorf("apply schema: %w", err)
	}
	if err := migrateTestResultPercentages(database); err != nil {
		return nil, err
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migrateTestResultPercentages converts the pre-percentage points column exactly once.
// The old column is intentionally retained so rows with an unknown test scale remain
// available for manual review; application code uses percentage thereafter.
func migrateTestResultPercentages(database *sql.DB) error {
	if _, err := database.Exec(`CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY)`); err != nil {
		return fmt.Errorf("create migrations table: %w", err)
	}
	var done int
	if err := database.QueryRow(`SELECT COUNT(*) FROM schema_migrations WHERE name = 'test-results-percentage-v1'`).Scan(&done); err != nil {
		return fmt.Errorf("check percentage migration: %w", err)
	}
	if done != 0 {
		return nil
	}

	rows, err := database.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		return fmt.Errorf("inspect test results: %w", err)
	}
	var hasPoints, hasPercentage bool
	for rows.Next() {
		var cid int
		var name, typ string
		var notnull, pk int
		var dflt any
		if err := rows.Scan(&cid, &name, &typ, &notnull, &dflt, &pk); err != nil {
			rows.Close()
			return err
		}
		if name == "points" {
			hasPoints = true
		}
		if name == "percentage" {
			hasPercentage = true
		}
	}
	rows.Close()
	if !hasPoints { // A fresh database already has the new semantics.
		_, err = database.Exec(`INSERT INTO schema_migrations(name) VALUES ('test-results-percentage-v1')`)
		return err
	}
	if !hasPercentage {
		if _, err = database.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`); err != nil {
			return fmt.Errorf("add percentage column: %w", err)
		}
	}

	warnRows, err := database.Query(`
		SELECT tr.id, t.running_number, r.points
		FROM test_results r JOIN test_registrations tr ON tr.id=r.test_registration_id
		JOIN tests t ON t.id=tr.test_id
		WHERE r.points IS NOT NULL AND (t.running_number NOT BETWEEN 1 AND 6 OR
		       (r.points * 100.0 / CASE WHEN t.running_number IN (3,6) THEN 30 ELSE 60 END) NOT BETWEEN 0 AND 100)`)
	if err != nil {
		return fmt.Errorf("find percentage migration warnings: %w", err)
	}
	for warnRows.Next() {
		var id, number int64
		var points float64
		if err := warnRows.Scan(&id, &number, &points); err == nil {
			log.Printf("WARNING: test result %d has test number %d / score %g; review percentage migration", id, number, points)
		}
	}
	warnRows.Close()
	_, err = database.Exec(`UPDATE test_results SET percentage = points * 100.0 /
		CASE WHEN test_registration_id IN (SELECT tr.id FROM test_registrations tr JOIN tests t ON t.id=tr.test_id WHERE t.running_number IN (3,6)) THEN 30 ELSE 60 END
		WHERE points IS NOT NULL AND test_registration_id IN (SELECT tr.id FROM test_registrations tr JOIN tests t ON t.id=tr.test_id WHERE t.running_number BETWEEN 1 AND 6)`)
	if err != nil {
		return fmt.Errorf("convert test result percentages: %w", err)
	}
	if _, err = database.Exec(`INSERT INTO schema_migrations(name) VALUES ('test-results-percentage-v1')`); err != nil {
		return fmt.Errorf("record percentage migration: %w", err)
	}
	return nil
}
