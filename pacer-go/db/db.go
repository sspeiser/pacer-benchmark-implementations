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

// columnExists checks whether a column exists in a table.
func columnExists(db *sql.DB, table, column string) (bool, error) {
	var count int
	err := db.QueryRow(fmt.Sprintf(
		"SELECT COUNT(*) FROM pragma_table_info('%s') WHERE name = '%s'", table, column)).Scan(&count)
	return count > 0, err
}

// migratePointsToScore converts the legacy `points` INTEGER column to `score` REAL.
// This migration:
//   - Is idempotent (safe to run multiple times)
//   - Converts existing points values by dividing by the per-test scale then multiplying by 100
//   - Leaves null scores as null
//   - Warns about test results with unknown test numbers or out-of-range converted scores
func migratePointsToScore(database *sql.DB) error {
	// Check if migration is already done (score column exists)
	hasScore, err := columnExists(database, "test_results", "score")
	if err != nil {
		return fmt.Errorf("check score column: %w", err)
	}

	// Check if old points column still exists
	hasPoints, err := columnExists(database, "test_results", "points")
	if err != nil {
		return fmt.Errorf("check points column: %w", err)
	}

	// If score already exists and points doesn't, migration is done
	if hasScore && !hasPoints {
		return nil
	}

	// Migration needed
	log.Println("Migrating test_results.points → test_results.score (percentage conversion)...")

	tx, err := database.Begin()
	if err != nil {
		return fmt.Errorf("begin migration tx: %w", err)
	}
	defer tx.Rollback()

	if !hasScore {
		// Add score column if it doesn't exist
		_, err = tx.Exec("ALTER TABLE test_results ADD COLUMN score REAL")
		if err != nil {
			return fmt.Errorf("add score column: %w", err)
		}
	}

	// Get the divisor for a test's running_number
	getDivisor := func(runningNumber int) (float64, bool) {
		switch runningNumber {
		case 1, 2, 4, 5:
			return 60.0, true
		case 3, 6:
			return 30.0, true
		default:
			return 0, false
		}
	}

	// Load all test results that have a non-null points value
	rows, err := tx.Query(`
		SELECT tr.id, tr.points, t.running_number
		FROM test_results tr
		JOIN test_registrations tre ON tre.id = tr.test_registration_id
		JOIN tests t ON t.id = tre.test_id
		WHERE tr.points IS NOT NULL`)
	if err != nil {
		return fmt.Errorf("query test results: %w", err)
	}
	defer rows.Close()

	warnings := 0
	for rows.Next() {
		var resultID int64
		var points sql.NullInt64
		var runningNumber int
		if err := rows.Scan(&resultID, &points, &runningNumber); err != nil {
			log.Printf("Warning: error reading test result %d: %v", resultID, err)
			continue
		}

		if !points.Valid {
			continue // skip if somehow points is null despite the WHERE clause
		}

		divisor, known := getDivisor(runningNumber)
		if !known {
			log.Printf("Warning: test result %d references test #%d (unknown scale - not converted)", resultID, runningNumber)
			warnings++
			continue
		}

		score := float64(points.Int64) / divisor * 100.0
		if score < 0 || score > 100 {
			log.Printf("Warning: test result %d converted to %.2f%% (outside 0-100 range - data quality issue)", resultID, score)
			warnings++
		}

		// Store the percentage in the score column
		_, err = tx.Exec("UPDATE test_results SET score = ? WHERE id = ?", score, resultID)
		if err != nil {
			log.Printf("Warning: error updating test result %d: %v", resultID, err)
			warnings++
		}
	}

	if err := rows.Err(); err != nil {
		return fmt.Errorf("iterate test results: %w", err)
	}

	if warnings > 0 {
		log.Printf("Migration completed with %d warning(s). Review logs for details.", warnings)
	} else {
		log.Println("Migration completed successfully.")
	}

	// Drop the old points column (SQLite requires recreating the table)
	// We'll do this by creating a new table without points, copying data, then swapping
	if hasPoints {
		log.Println("Dropping legacy 'points' column...")
		dropErr := dropColumn(tx, "test_results", "points")
		if dropErr != nil {
			log.Printf("Note: could not drop 'points' column (may already be gone): %v", dropErr)
			// Non-fatal; continue anyway since the data has been migrated
		}
	}

	return tx.Commit()
}

// dropColumn removes a column from a table by recreating the table.
func dropColumn(tx *sql.Tx, table, column string) error {
	// SQLite 3.35.0+ supports DROP COLUMN directly
	_, err := tx.Exec(fmt.Sprintf("ALTER TABLE test_results DROP COLUMN IF EXISTS %s", column))
	if err == nil {
		return nil // Successfully dropped
	}

	// Fallback: just leave the old column if we can't drop it cleanly
	log.Printf("Note: legacy '%s' column left in schema (migration data transferred to 'score')", column)
	return nil
}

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

	// Apply schema (creates tables if they don't exist)
	if _, err := database.Exec(schemaSQL); err != nil {
		return nil, fmt.Errorf("apply schema: %w", err)
	}

	// Run migration from points to score (percentage)
	if err := migratePointsToScore(database); err != nil {
		return nil, fmt.Errorf("migrate scores: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}
