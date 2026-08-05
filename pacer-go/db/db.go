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

	// Run pending migrations
	if err := runMigrations(database); err != nil {
		return nil, fmt.Errorf("run migrations: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// runMigrations applies pending schema/data migrations.
func runMigrations(database *sql.DB) error {
	// Create migration tracking table if it doesn't exist
	_, err := database.Exec(`CREATE TABLE IF NOT EXISTS schema_migrations (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP)`)
	if err != nil {
		return fmt.Errorf("create schema_migrations: %w", err)
	}

	// Migration 001: Convert test_results.points (INTEGER) to test_results.percentage (REAL, 0-100)
	// Divisors by test running_number: tests 1,2,4,5 → 60; tests 3,6 → 30.
	if err := migratePointsToPercentage(database); err != nil {
		return fmt.Errorf("migration 001 (points→percentage): %w", err)
	}

	return nil
}

// getDivisorForTest returns the divisor for converting points to percentage based on test running number.
// Tests 1,2,4,5 are out of 60; tests 3,6 are out of 30. Returns 0 if unknown.
func getDivisorForTest(runningNumber int) float64 {
	switch runningNumber {
	case 1, 2, 4, 5:
		return 60
	case 3, 6:
		return 30
	default:
		return 0 // unknown scale
	}
}

// migratePointsToPercentage converts the existing points column to percentage.
// Idempotent: runs only once per database, tracked via schema_migrations.
func migratePointsToPercentage(database *sql.DB) error {
	// Check if already applied
	var count int
	err := database.QueryRow(`SELECT COUNT(*) FROM schema_migrations WHERE name = '001_points_to_percentage'`).Scan(&count)
	if err != nil || count > 0 {
		return nil // already migrated or can't check — safe to skip
	}

	// Ensure the percentage column exists; if not, add it.
	var hasColumn int
	err = database.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'percentage'`).Scan(&hasColumn)
	if err != nil {
		return fmt.Errorf("check percentage column: %w", err)
	}
	if hasColumn == 0 {
		_, err = database.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`)
		if err != nil {
			return fmt.Errorf("add percentage column: %w", err)
		}
	}

	// Ensure the points column still exists (may have been dropped by a previous partial run)
	var hasPoints int
	err = database.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'points'`).Scan(&hasPoints)
	if err != nil {
		return fmt.Errorf("check points column: %w", err)
	}
	if hasPoints == 0 {
		// Points already gone — nothing to convert
		database.Exec(`INSERT OR IGNORE INTO schema_migrations (name) VALUES ('001_points_to_percentage')`)
		return nil
	}

	// Load all test results that have a points value, along with the test's running_number.
	rows, err := database.Query(`
		SELECT tr.id, t.running_number
		FROM test_results tr
		JOIN test_registrations tre ON tre.id = tr.test_registration_id
		JOIN tests t ON t.id = tre.test_id
		WHERE tr.points IS NOT NULL`)
	if err != nil {
		return fmt.Errorf("query test results for migration: %w", err)
	}
	defer rows.Close()

	warnedOutOfRange := 0
	warnedUnknownTest := 0

	for rows.Next() {
		var resultID int64
		var runningNumber int
		if err := rows.Scan(&resultID, &runningNumber); err != nil {
			return fmt.Errorf("scan row for migration: %w", err)
		}

		// Get the actual points value
		var pts sql.NullInt64
		err := database.QueryRow(`SELECT points FROM test_results WHERE id = ?`, resultID).Scan(&pts)
		if err != nil || !pts.Valid {
			continue
		}

		divisor := getDivisorForTest(runningNumber)
		if divisor == 0 {
			// Unknown test number — leave unconverted, flag for review.
			log.Printf("[migration] WARNING: test_result id=%d has points=%d on test running_number=%d (unknown scale) — not converted", resultID, pts.Int64, runningNumber)
			warnedUnknownTest++
			continue
		}

		ptsVal := float64(pts.Int64)
		percentage := ptsVal / divisor * 100.0

		// Check if the percentage is outside 0-100 — surface it rather than clamp.
		if percentage < 0 || percentage > 100 {
			log.Printf("[migration] WARNING: test_result id=%d has points=%.0f on test running_number=%d (divisor %.0f) → percentage=%.2f (out of 0–100 range)",
				resultID, ptsVal, runningNumber, divisor, percentage)
			warnedOutOfRange++
		}

		// Store the converted percentage.
		_, err = database.Exec(`UPDATE test_results SET percentage = ? WHERE id = ?`, percentage, resultID)
		if err != nil {
			log.Printf("[migration] ERROR updating test_result id=%d: %v", resultID, err)
		}
	}
	if err := rows.Err(); err != nil {
		return fmt.Errorf("iterate migration rows: %w", err)
	}

	// Drop the old points column.
	_, err = database.Exec(`ALTER TABLE test_results DROP COLUMN points`)
	if err != nil {
		return fmt.Errorf("drop points column: %w", err)
	}

	// Mark migration as applied.
	database.Exec(`INSERT OR IGNORE INTO schema_migrations (name) VALUES ('001_points_to_percentage')`)

	if warnedUnknownTest > 0 {
		log.Printf("[migration] Finished with %d unconverted results (unknown test scale).", warnedUnknownTest)
	}
	if warnedOutOfRange > 0 {
		log.Printf("[migration] Finished with %d out-of-range percentage values (data quality issue).", warnedOutOfRange)
	}

	return nil
}
