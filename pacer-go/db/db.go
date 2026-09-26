package db

import (
	"context"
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

	// Apply schema (creates tables if they don't exist)
	if _, err := database.Exec(schemaSQL); err != nil {
		return nil, fmt.Errorf("apply schema: %w", err)
	}

	// Run migration from points to percentage if needed
	if err := migratePointsToPercentage(database); err != nil {
		return nil, fmt.Errorf("migrate points to percentage: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// divisorForTestNumber returns the point scale for a given test number.
// Tests 1, 2, 4, 5 are out of 60; tests 3, 6 are out of 30.
// Returns 0 if the test number has no known scale.
func divisorForTestNumber(n int) int {
	switch n {
	case 1, 2, 4, 5:
		return 60
	case 3, 6:
		return 30
	}
	return 0
}

// columnExists checks if a column exists in a table
func columnExists(database *sql.DB, table, col string) (bool, error) {
	var count int
	err := database.QueryRowContext(context.Background(),
		`SELECT COUNT(*) FROM pragma_table_info(?) WHERE name = ?`, table, col).Scan(&count)
	return count == 1, err
}

// migratePointsToPercentage converts the old points-based test_results to percentage-based.
// This is idempotent: safe to run when the column already exists or data already converted.
func migratePointsToPercentage(database *sql.DB) error {
	ctx := context.Background()

	// Check if 'percentage' column already exists (already migrated)
	hasPercentage, err := columnExists(database, "test_results", "percentage")
	if err != nil {
		return fmt.Errorf("check percentage column: %w", err)
	}
	if hasPercentage {
		log.Println("Migration skipped: test_results already has percentage column")
		return nil
	}

	// Check if the 'points' column exists (needs migration)
	hasPoints, err := columnExists(database, "test_results", "points")
	if err != nil {
		return fmt.Errorf("check points column: %w", err)
	}
	if !hasPoints {
		// Neither points nor percentage — this is a fresh DB or unusual state
		return nil
	}

	log.Println("Migrating test_results: converting points to percentage...")

	// Load all test results that have points, along with the test's running_number
	rows, err := database.QueryContext(ctx, `
		SELECT res.id, t.running_number, res.points
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
	`)
	if err != nil {
		return fmt.Errorf("query test_results for migration: %w", err)
	}
	defer rows.Close()

	// We'll collect updated values and apply in a transaction
	tx, err := database.BeginTx(ctx, nil)
	if err != nil {
		return fmt.Errorf("begin migration transaction: %w", err)
	}
	defer tx.Rollback()

	converted := 0
	skippedNull := 0
	unknownScale := 0
	outOfRange := 0

	stmt, err := tx.PrepareContext(ctx, `UPDATE test_results SET points = ?, passed = ? WHERE id = ?`)
	if err != nil {
		return fmt.Errorf("prepare update statement: %w", err)
	}
	defer stmt.Close()

	for rows.Next() {
		var resultID int64
		var runningNumber int
		var points sql.NullInt64
		if err := rows.Scan(&resultID, &runningNumber, &points); err != nil {
			continue
		}

		// Fetch passed status too to preserve it
		var passedVal sql.NullInt64
		database.QueryRowContext(ctx, `SELECT passed FROM test_results WHERE id = ?`, resultID).Scan(&passedVal)

		if !points.Valid {
			// No points recorded (null) — stays null
			skippedNull++
			continue
		}

		d := divisorForTestNumber(runningNumber)
		if d == 0 {
			// Unknown scale — leave unconverted and warn
			log.Printf("[migration WARN] test_result ID %d: test number %d has no known point scale, leaving unconverted",
				resultID, runningNumber)
			unknownScale++
			continue
		}

		// Convert points to percentage: pct = points / divisor * 100
		pct := float64(points.Int64) / float64(d) * 100.0

		// Store as the converted value (we'll rename column after)
		_, err := stmt.ExecContext(ctx, pct, passedVal, resultID)
		if err != nil {
			log.Printf("[migration WARN] failed to update test_result ID %d: %v", resultID, err)
		}

		if pct < 0 || pct > 100 {
			log.Printf("[migration WARN] test_result ID %d (test #%d): converted value %.2f%% is outside 0-100 range", resultID, runningNumber, pct)
			outOfRange++
		}

		converted++
	}

	if err := rows.Err(); err != nil {
		return fmt.Errorf("iterating test_results for migration: %w", err)
	}

	// Commit the UPDATE statements first (before table structure changes)
	err = tx.Commit()
	if err != nil {
		return fmt.Errorf("commit migration transaction: %w", err)
	}

	// Rename the points column to percentage (now it holds percentage values)
	// SQLite ALTER TABLE fails if there's an active transaction, so we do it after commit
	_, err = database.ExecContext(ctx, `ALTER TABLE test_results RENAME COLUMN points TO percentage`)
	if err != nil {
		return fmt.Errorf("rename points to percentage column: %w", err)
	}

	log.Printf("Migration complete: %d converted, %d skipped (null), %d unknown scale, %d out of range warnings",
		converted, skippedNull, unknownScale, outOfRange)

	return nil
}
