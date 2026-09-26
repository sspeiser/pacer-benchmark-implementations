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

// scaleMap returns the divisor for a test's sequence number.
// Tests 1,2,4,5 use scale 60; tests 3,6 use scale 30;
// tests outside 1-6 return -1 (unknown scale).
func scaleMap(testNumber int) int {
	switch testNumber {
	case 1, 2, 4, 5:
		return 60
	case 3, 6:
		return 30
	default:
		return -1
	}
}

// migrateTestResults migrates the old points-based test_results schema to the new percentage-based schema.
// It is idempotent and safe to run multiple times.

// migrateTestResults migrates the old points-based test_results schema to the new percentage-based schema.
// It is idempotent and safe to run multiple times.
func migrateTestResults(database *sql.DB) error {
	ctx := context.Background()

	// Check if migration has already been done (no 'points' column exists)
	var colCount int
	err := database.QueryRowContext(ctx,
		`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'points'`).Scan(&colCount)
	if err != nil {
		return fmt.Errorf("check points column: %w", err)
	}

	// If no 'points' column found, migration already done or not needed
	if colCount == 0 {
		log.Println("Migration: 'points' column not found, migration complete or not needed")
		return nil
	}

	log.Println("Migration: converting test_results from points to percentage")

	// Ensure percentage column exists
	var pctCount int
	err = database.QueryRowContext(ctx,
		`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'percentage'`).Scan(&pctCount)
	if err != nil {
		return fmt.Errorf("check percentage column: %w", err)
	}

	if pctCount == 0 {
		_, err := database.ExecContext(ctx, `ALTER TABLE test_results ADD COLUMN percentage REAL`)
		if err != nil {
			return fmt.Errorf("add percentage column: %w", err)
		}
		log.Println("Migration: added 'percentage' column")
	}

	// Convert existing rows that have points but no percentage yet (or reconvert all for safety)
	// Using COALESCE to prefer existing percentage if set, otherwise convert from points
	rows, err := database.QueryContext(ctx, `
		SELECT tr.id, tr.points, t.running_number, 
		       CASE WHEN tr.percentage IS NOT NULL THEN 1 ELSE 0 END as has_pct
		FROM test_results tr
		JOIN test_registrations tre ON tre.id = tr.test_registration_id
		JOIN tests t ON t.id = tre.test_id
		WHERE tr.points IS NOT NULL`)
	if err != nil {
		return fmt.Errorf("query test_results: %w", err)
	}
	defer rows.Close()

	hadWarnings := false
	conversionCount := 0
	for rows.Next() {
		var id int64
		var points sql.NullInt64
		var runningNumber int
		var hasPct int
		if err := rows.Scan(&id, &points, &runningNumber, &hasPct); err != nil {
			log.Printf("Migration: error scanning row %d: %v", id, err)
			continue
		}

		if !points.Valid {
			continue
		}

		// If this row already has percentage and points is unchanged (likely was never converted before),
		// only convert if percentage is NULL or 0
		pointsVal := float64(points.Int64)
		scale := scaleMap(runningNumber)
		
		if scale == -1 {
			log.Printf("Migration: WARNING - test result id=%d has test running_number=%d (scale unknown), leaving unconverted",
				id, runningNumber)
			hadWarnings = true
			continue
		}

		percentage := pointsVal / float64(scale) * 100.0

		// Check if the converted value is outside 0-100 range - warn but still store
		if percentage < 0 || percentage > 100 {
			log.Printf("Migration: WARNING - test result id=%d converts to %.2f%% (outside 0-100), data quality issue",
				id, percentage)
			hadWarnings = true
		}

		// Update the percentage
		_, err := database.ExecContext(ctx,
			`UPDATE test_results SET percentage = ? WHERE id = ?`, percentage, id)
		if err != nil {
			log.Printf("Migration: error updating row %d: %v", id, err)
			continue
		}
		conversionCount++
	}

	if err := rows.Err(); err != nil {
		return fmt.Errorf("iterating test_results: %w", err)
	}
	log.Printf("Migration: converted %d test results", conversionCount)

	// Now recreate the table without points column
	log.Println("Migration: recreating test_results table without points column")
	
	// Temporarily disable foreign keys for table recreation
	database.ExecContext(ctx, `PRAGMA foreign_keys = OFF`)
	
	_, err = database.ExecContext(ctx, `
		CREATE TABLE IF NOT EXISTS test_results_new (
		  id INTEGER PRIMARY KEY AUTOINCREMENT,
		  test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id) ON DELETE CASCADE,
		  attended INTEGER NOT NULL DEFAULT 0,
		  percentage REAL,
		  passed INTEGER,
		  notes TEXT NOT NULL DEFAULT '',
		  recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
		  recorded_by_id INTEGER NOT NULL REFERENCES users(id)
	);`)
	if err != nil {
		database.ExecContext(ctx, `PRAGMA foreign_keys = ON`)
		return fmt.Errorf("create new test_results table: %w", err)
	}

	_, err = database.ExecContext(ctx, `
		INSERT OR REPLACE INTO test_results_new (id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id)
		SELECT id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id
		FROM test_results;`)
	if err != nil {
		database.ExecContext(ctx, `PRAGMA foreign_keys = ON`)
		return fmt.Errorf("copy data to new table: %w", err)
	}

	_, err = database.ExecContext(ctx, `DROP TABLE IF EXISTS test_results;`)
	if err != nil {
		database.ExecContext(ctx, `PRAGMA foreign_keys = ON`)
		return fmt.Errorf("drop old table: %w", err)
	}

	_, err = database.ExecContext(ctx, `ALTER TABLE test_results_new RENAME TO test_results;`)
	if err != nil {
		database.ExecContext(ctx, `PRAGMA foreign_keys = ON`)
		return fmt.Errorf("rename new table: %w", err)
	}
	
	// Re-enable foreign keys
	database.ExecContext(ctx, `PRAGMA foreign_keys = ON`)

	if hadWarnings {
		log.Println("Migration completed with warnings - check log for details")
	} else {
		log.Println("Migration: test results successfully converted to percentage format")
	}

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

	// Apply schema
	if _, err := database.Exec(schemaSQL); err != nil {
		return nil, fmt.Errorf("apply schema: %w", err)
	}

	// Run migration from points to percentage
	if err := migrateTestResults(database); err != nil {
		return nil, fmt.Errorf("migrate test_results: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}
