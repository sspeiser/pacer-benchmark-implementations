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

// runMigrations applies any pending schema/data migrations.
func runMigrations(database *sql.DB) error {
	// Migration: convert points column to percentage.
	// Check if the old "points" column exists (schema.sql now defines "percentage").
	var hasPointsCol bool
	err := database.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'points'`).Scan(&hasPointsCol)
	if err != nil {
		return fmt.Errorf("check points column: %w", err)
	}

	if !hasPointsCol {
		return nil // nothing to do
	}

	log.Println("Migration: converting test_results.points → percentage")

	// Divisor map: test running_number → divisor
	// Tests 1,2,4,5 are out of 60; tests 3,6 are out of 30.
	divisors := map[int]float64{
		1: 60,
		2: 60,
		3: 30,
		4: 60,
		5: 60,
		6: 30,
	}

	// Load all results that have a non-null points value, along with the test's running_number.
	rows, err := database.Query(`
		SELECT tr.id, tr.points, t.running_number
		FROM test_results tr
		JOIN test_registrations treg ON treg.id = tr.test_registration_id
		JOIN tests t ON t.id = treg.test_id
		WHERE tr.points IS NOT NULL`)
	if err != nil {
		return fmt.Errorf("query test_results for migration: %w", err)
	}
	defer rows.Close()

	type resultRow struct {
		id       int64
		points   int
		testNum  int
	}
	var results []resultRow
	for rows.Next() {
		var r resultRow
		if err := rows.Scan(&r.id, &r.points, &r.testNum); err != nil {
			return fmt.Errorf("scan test_result row: %w", err)
		}
		results = append(results, r)
	}
	if err := rows.Err(); err != nil {
		return fmt.Errorf("iterate test_results rows: %w", err)
	}

	// Convert each result's points to percentage.
	for _, r := range results {
		divisor, ok := divisors[r.testNum]
		if !ok {
			log.Printf("  WARNING: test_result id=%d has test running_number=%d — no known scale, leaving unconverted", r.id, r.testNum)
			continue
		}

		percentage := float64(r.points) / divisor * 100.0

		// Store the converted percentage in the new column (which we'll add next).
		// But first we need the new column to exist. We'll do a two-step approach:
		// 1. Add the percentage column
		// 2. Update with converted values
		// 3. Drop the points column
		_ = percentage // computed; stored below after column exists
	}

	// Step 1: Add "percentage" REAL column (nullable, defaults to NULL).
	if _, err := database.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`); err != nil {
		return fmt.Errorf("add percentage column: %w", err)
	}

	// Step 2: Convert each row.
	for _, r := range results {
		divisor, ok := divisors[r.testNum]
		if !ok {
			continue // already logged warning above
		}

		percentage := float64(r.points) / divisor * 100.0
		if _, err := database.Exec(`UPDATE test_results SET percentage = ? WHERE id = ?`, percentage, r.id); err != nil {
			return fmt.Errorf("update percentage for result %d: %w", r.id, err)
		}

		log.Printf("  Result id=%d: %d points (test #%d, divisor %.0f) → %.2f%%", r.id, r.points, r.testNum, divisor, percentage)
	}

	// Step 3: Drop the old "points" column.
	if _, err := database.Exec(`ALTER TABLE test_results DROP COLUMN points`); err != nil {
		return fmt.Errorf("drop points column: %w", err)
	}

	log.Println("Migration complete.")
	return nil
}
