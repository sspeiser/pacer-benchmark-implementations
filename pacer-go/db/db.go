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

// isMigrationApplied checks if a migration has already been applied.
func isMigrationApplied(db *sql.DB, name string) bool {
	var count int
	err := db.QueryRow("SELECT COUNT(*) FROM schema_migrations WHERE name = ?", name).Scan(&count)
	return err == nil && count > 0
}

// markMigrationApplied records that a migration has been applied.
func markMigrationApplied(db *sql.DB, name string) {
	db.Exec("INSERT OR IGNORE INTO schema_migrations (name) VALUES (?)", name)
}

// runMigrations applies all pending migrations in order.
func runMigrations(database *sql.DB) error {
	// Migration 001: Convert test result points to percentages
	if !isMigrationApplied(database, "001_points_to_percentages") {
		log.Println("Applying migration: 001_points_to_percentages")

		// First, check for unmapped/out-of-range test numbers and log warnings
		unmappedRows, err := database.Query(`
			SELECT tr.id, t.running_number, res.points FROM test_registrations tr
			JOIN tests t ON t.id = tr.test_id
			LEFT JOIN test_results res ON res.test_registration_id = tr.id
			WHERE res.points IS NOT NULL
			AND (
				-- Unmapped test numbers (not in 1,2,3,4,5,6)
				t.running_number NOT IN (1, 2, 3, 4, 5, 6)
				OR
				-- Would result in out-of-range percentage (> 100)
				(t.running_number IN (1, 2, 4, 5) AND CAST(res.points AS REAL) * 100 / 60 > 100)
				OR
				(t.running_number IN (3, 6) AND CAST(res.points AS REAL) * 100 / 30 > 100)
			)
		`)
		if err == nil {
			defer unmappedRows.Close()
			for unmappedRows.Next() {
				var regID int64
				var testNum int
				var points sql.NullInt64
				if err := unmappedRows.Scan(&regID, &testNum, &points); err == nil && points.Valid {
					log.Printf("WARNING: Registration %d (test #%d) with raw points %d would produce out-of-range percentage - leaving unconverted", regID, testNum, points.Int64)
				}
			}
		}

		// Update points only for valid mappings that stay in 0-100 range
		_, err = database.Exec(`
			UPDATE test_results
			SET points = CASE
				WHEN (SELECT t.running_number FROM tests t
				      JOIN test_registrations tr ON tr.test_id = t.id
				      WHERE tr.id = test_results.test_registration_id) IN (1, 2, 4, 5)
				     AND points IS NOT NULL
					AND CAST(points AS REAL) * 100 / 60 <= 100
				THEN CAST(CAST(points AS REAL) * 100 / 60 AS INTEGER)
				WHEN (SELECT t.running_number FROM tests t
				      JOIN test_registrations tr ON tr.test_id = t.id
				      WHERE tr.id = test_results.test_registration_id) IN (3, 6)
				     AND points IS NOT NULL
					AND CAST(points AS REAL) * 100 / 30 <= 100
				THEN CAST(CAST(points AS REAL) * 100 / 30 AS INTEGER)
				ELSE points
			END
			WHERE points IS NOT NULL
		`)
		if err != nil {
			return fmt.Errorf("migration 001: %w", err)
		}

		markMigrationApplied(database, "001_points_to_percentages")
		log.Println("Migration 001 applied successfully")
	}

	return nil
}
