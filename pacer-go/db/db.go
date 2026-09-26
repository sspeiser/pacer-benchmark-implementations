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

	// Run migrations
	if err := runMigrations(database); err != nil {
		return nil, fmt.Errorf("run migrations: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// Migration tracking table
const migrationCreateSQL = `
CREATE TABLE IF NOT EXISTS schema_migrations (
	id INTEGER PRIMARY KEY AUTOINCREMENT,
	migration_name TEXT UNIQUE NOT NULL,
	applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);
`

func runMigrations(db *sql.DB) error {
	// Create migration tracking table
	_, err := db.Exec(migrationCreateSQL)
	if err != nil {
		return fmt.Errorf("create migrations table: %w", err)
	}

	// Migration 1: Convert points to percentages
	if isMigrationApplied(db, "points_to_pct") {
		log.Println("Migration 'points_to_pct' already applied, skipping.")
	} else {
		log.Println("Running migration 'points_to_pct': converting raw points to percentages...")
		if err := migratePointsToPct(db); err != nil {
			return fmt.Errorf("migration points_to_pct failed: %w", err)
		}
		// Record migration
		_, err = db.Exec(`INSERT OR IGNORE INTO schema_migrations (migration_name) VALUES ('points_to_pct')`)
		if err != nil {
			return fmt.Errorf("record migration points_to_pct: %w", err)
		}
		log.Println("Migration 'points_to_pct' applied successfully.")
	}

	return nil
}

// migratePointsToPct converts raw points to percentages based on test running_number.
// Sequences 1,2,4,5: divide by 60; Sequences 3,6: divide by 30.
// Outside 1-6: flagged as unconverted.
func migratePointsToPct(db *sql.DB) error {
	// Add columns if they don't exist (idempotent)
	_, err := db.Exec(`ALTER TABLE test_results ADD COLUMN points_pct REAL`) // will fail if exists, ignore
	_ = err // ignore duplicate column errors

	_, err = db.Exec(`ALTER TABLE test_results ADD COLUMN points_unconverted INTEGER DEFAULT 0`) // will fail if exists, ignore
	_ = err // ignore duplicate column errors

	// Convert using JOIN - sequences 1,2,4,5 divide by 60, sequences 3,6 divide by 30
	_, err = db.Exec(`
		UPDATE test_results SET
			points_pct = CASE
				WHEN test_results.points IS NULL THEN NULL
				WHEN t.running_number IN (1, 2, 4, 5) THEN CAST(test_results.points AS REAL) / 60.0
				WHEN t.running_number IN (3, 6) THEN CAST(test_results.points AS REAL) / 30.0
				ELSE test_results.points * 1.0 -- unconverted, flag below
			END,
			points_unconverted = CASE
				WHEN test_results.points IS NULL THEN 0
				WHEN t.running_number NOT IN (1, 2, 3, 4, 5, 6) THEN 1
				ELSE 0
			END
		FROM test_results
		JOIN test_registrations tr ON tr.id = test_results.test_registration_id
		JOIN tests t ON t.id = tr.test_id
	`)
	if err != nil {
		return fmt.Errorf("convert points: %w", err)
	}

	log.Println("Points converted to percentages successfully.")
	return nil
}

func isMigrationApplied(db *sql.DB, name string) bool {
	var count int
	err := db.QueryRow(`SELECT COUNT(*) FROM schema_migrations WHERE migration_name = ?`, name).Scan(&count)
	if err != nil {
		log.Printf("Check migration '%s' error: %v", name, err)
		return false
	}
	return count > 0
}
