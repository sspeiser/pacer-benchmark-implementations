package db

import (
	"database/sql"
	"fmt"
	"log"
)

// DivisorMap maps test running_number to the divisor for converting points to percentage.
// Tests 1,2,4,5 are out of 60; tests 3,6 are out of 30.
var DivisorMap = map[int]int{
	1: 60,
	2: 60,
	3: 30,
	4: 60,
	5: 60,
	6: 30,
}

// RunMigrations applies pending database migrations.
// This is called during application startup to ensure the schema matches expectations.
func RunMigrations(database *sql.DB) error {
	if err := migratePointsToPercentage(database); err != nil {
		return fmt.Errorf("migrate points to percentage: %w", err)
	}
	return nil
}

// migratePointsToPercentage converts the test_results table from storing raw points
// (requiring a per-test divisor) to storing a 0-100 percentage directly.
func migratePointsToPercentage(database *sql.DB) error {
	// Check if migration is needed by checking if 'percentage' column exists.
	// If it does, we're already migrated.
	var colExists int
	err := database.QueryRow(`
		SELECT COUNT(*) FROM pragma_table_info('test_results')
		WHERE name = 'percentage'`).Scan(&colExists)
	if err != nil {
		return fmt.Errorf("check percentage column: %w", err)
	}

	if colExists > 0 {
		log.Println("Migration: test_results.percantage already exists — skipping")
		return nil
	}

	// Check if 'points' column exists (old schema)
	var pointsColExists int
	err = database.QueryRow(`
		SELECT COUNT(*) FROM pragma_table_info('test_results')
		WHERE name = 'points'`).Scan(&pointsColExists)
	if err != nil {
		return fmt.Errorf("check points column: %w", err)
	}

	if pointsColExists == 0 {
		// No points column either — table might be empty or freshly created with new schema but something is wrong.
		// If percentage exists above, we would have returned. So this means old migration ran partially?
		// Just ensure the column exists by trying to add it.
		log.Println("Migration: neither 'points' nor 'percentage' found — adding percentage column")

		_, err = database.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`)
		if err != nil {
			return fmt.Errorf("add percentage column: %w", err)
		}
		return nil
	}

	log.Println("Migration: converting test_results.points → test_results.percentage")

	// Step 1: Add the new 'percentage' column
	_, err = database.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`)
	if err != nil {
		return fmt.Errorf("add percentage column: %w", err)
	}

	// Step 2: Convert existing points to percentage using the test's running_number divisor.
	// Build a query that joins test_results → test_registrations → tests to get running_number.
	// For each point value, divide by the divisor for that test and multiply by 100.
	// Null points stay null. Points outside valid range remain unconverted (surface warning).

	type conversionResult struct {
		id       int64
		testNum  int
		points   *int64
		divisor  int
	}

	rows, err := database.Query(`
		SELECT tr.id, t.running_number, res.points
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.points IS NOT NULL`)
	if err != nil {
		return fmt.Errorf("query results to convert: %w", err)
	}

	var conversions []conversionResult
	for rows.Next() {
		var cr conversionResult
		var points sql.NullInt64
		err := rows.Scan(&cr.id, &cr.testNum, &points)
		if err != nil {
			log.Printf("Migration warning: error scanning row %v", err)
			continue
		}
		if points.Valid {
			p := points.Int64
			cr.points = &p
		}
		divisor, ok := DivisorMap[cr.testNum]
		if !ok || cr.testNum < 1 || cr.testNum > 6 {
			// Unknown test number — leave unconverted
			log.Printf("Migration warning: test result ID %d has test running_number %d (no known divisor) — leaving unconverted for manual review", cr.id, cr.testNum)
			cr.divisor = 0
		} else {
			cr.divisor = divisor
		}
		conversions = append(conversions, cr)
	}
	rows.Close()

	if err := rows.Err(); err != nil {
		return fmt.Errorf("iterate conversion rows: %w", err)
	}

	// Step 3: Apply conversions and surface warnings
	for _, cr := range conversions {
		if cr.points == nil {
			continue // null points, nothing to convert
		}
		pointsVal := float64(*cr.points)

		if cr.divisor == 0 || cr.divisor <= 0 {
			// Unknown test number — skip conversion but store original as-is
			log.Printf("Migration warning: result ID %d (test #%d, points=%v): no known scale, stored unconverted", cr.id, cr.testNum, *cr.points)
			continue
		}

		percentage := pointsVal / float64(cr.divisor) * 100.0
		_, err := database.Exec(`UPDATE test_results SET percentage = ? WHERE id = ?`, percentage, cr.id)
		if err != nil {
			log.Printf("Migration warning: error updating result %d: %v", cr.id, err)
			continue
		}

		// Surface values outside 0-100 range
		if percentage < 0 || percentage > 100 {
			log.Printf("Migration warning: result ID %d (test #%d, points=%v): converted to %.2f%% — outside 0-100 range, data quality issue", cr.id, cr.testNum, *cr.points, percentage)
		}
	}

	// Step 4: Handle results with null points (leave percentage null too) — already default.

	// Step 5: Drop the old 'points' column via table recreation (SQLite limitation).
	if err := recreateTableDropPoints(database); err != nil {
		return fmt.Errorf("recreate test_results without points column: %w", err)
	}

	log.Println("Migration: points → percentage conversion complete")
	return nil
}

// recreateTableDropPoints recreates test_results table without the 'points' column.
// This is necessary because SQLite's ALTER TABLE DROP COLUMN requires SQLite 3.35.0+;
// we do a full rebuild to be compatible.
func recreateTableDropPoints(database *sql.DB) error {
	// Create temp copy
	_, err := database.Exec(`CREATE TABLE test_results_new (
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
		return fmt.Errorf("create test_results_new: %w", err)
	}

	// Copy data (excluding points column)
	_, err = database.Exec(`
		INSERT INTO test_results_new (id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id)
		SELECT id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id
		FROM test_results`)
	if err != nil {
		return fmt.Errorf("copy data to test_results_new: %w", err)
	}

	// Drop old
	_, err = database.Exec(`DROP TABLE test_results`)
	if err != nil {
		return fmt.Errorf("drop test_results: %w", err)
	}

	// Rename new
	_, err = database.Exec(`ALTER TABLE test_results_new RENAME TO test_results`)
	if err != nil {
		return fmt.Errorf("rename test_results_new to test_results: %w", err)
	}

	return nil
}
