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

	// Run migration for points -> percentage
	if err := migratePointsToPercentage(database); err != nil {
		return nil, fmt.Errorf("migrate points to percentage: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// migratePointsToPercentage converts old points scores to percentages.
// This is idempotent: if the percentage column already has data, it skips.
func migratePointsToPercentage(db *sql.DB) error {
	// Check if the old points column still exists
	var pointsColumnCount int
	err := db.QueryRow(`
		SELECT COUNT(*)
		FROM pragma_table_info('test_results')
		WHERE name = 'points'
	`).Scan(&pointsColumnCount)
	if err != nil {
		return err
	}

	// If the points column doesn't exist, we're done (already migrated)
	if pointsColumnCount == 0 {
		return nil
	}

	// Check if percentage column exists
	var percentageColumnCount int
	err = db.QueryRow(`
		SELECT COUNT(*)
		FROM pragma_table_info('test_results')
		WHERE name = 'percentage'
	`).Scan(&percentageColumnCount)
	if err != nil {
		return err
	}

	// If percentage column doesn't exist, add it
	if percentageColumnCount == 0 {
		_, err := db.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`)
		if err != nil {
			return fmt.Errorf("adding percentage column: %w", err)
		}
	}

	// Check if we've already migrated (by seeing if percentage column has data)
	var percentageCount int
	err = db.QueryRow(`
		SELECT COUNT(*)
		FROM test_results
		WHERE percentage IS NOT NULL
	`).Scan(&percentageCount)
	if err != nil {
		return err
	}

	// If percentage column already has data, assume migration was done
	if percentageCount > 0 {
		return nil
	}

	// Perform the migration
	rows, err := db.Query(`
		SELECT tr.id, tr.points, t.running_number
		FROM test_results tr
		JOIN test_registrations reg ON reg.id = tr.test_registration_id
		JOIN tests t ON t.id = reg.test_id
		WHERE tr.points IS NOT NULL
	`)
	if err != nil {
		return err
	}
	defer rows.Close()

	var warnings []string
	for rows.Next() {
		var id int64
		var points int
		var testNum int
		if err := rows.Scan(&id, &points, &testNum); err != nil {
			continue
		}

		var percentage *float64
		scale := getTestScale(testNum)
		if scale == 0 {
			warnings = append(warnings, fmt.Sprintf("Test result ID %d has unknown test number %d (scale unknown), leaving unconverted", id, testNum))
		} else {
			pct := float64(points) / float64(scale) * 100.0
			if pct < 0 || pct > 100 {
				warnings = append(warnings, fmt.Sprintf("Test result ID %d converts to %.2f%% (outside 0-100 range), storing as-is", id, pct))
			}
			percentage = &pct
		}

		// Update the record
		_, err := db.Exec(`
			UPDATE test_results
			SET percentage = ?
			WHERE id = ?
		`, percentage, id)
		if err != nil {
			return err
		}
	}

	// Print any warnings
	if len(warnings) > 0 {
		log.Printf("Points to Percentage Migration - %d warnings:", len(warnings))
		for _, w := range warnings {
			log.Printf("  - %s", w)
		}
	}

	// Delete the old points column (this requires recreating the table in SQLite)
	// For now, we'll just leave it as is since SQLite doesn't support DROP COLUMN easily
	// The new code won't use it anyway
	log.Printf("Points to Percentage Migration: Successfully migrated data to percentage column")

	return nil
}

// getTestScale returns the scale for a test by its running_number (1-indexed).
// Tests 1,2,4,5 are out of 60; tests 3,6 are out of 30; others return 0 (unknown).
func getTestScale(testNum int) int {
	switch testNum {
	case 1, 2, 4, 5:
		return 60
	case 3, 6:
		return 30
	default:
		return 0
	}
}
