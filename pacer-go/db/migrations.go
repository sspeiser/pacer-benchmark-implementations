package db

import (
	"database/sql"
	"fmt"
	"log"
)

// RunMigrations runs all pending migrations.
func RunMigrations(db *sql.DB) error {
	// Create migrations table if it doesn't exist
	_, err := db.Exec(`
		CREATE TABLE IF NOT EXISTS schema_migrations (
			id INTEGER PRIMARY KEY AUTOINCREMENT,
			name TEXT UNIQUE NOT NULL,
			applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
		)
	`)
	if err != nil {
		return fmt.Errorf("create migrations table: %w", err)
	}

	// Check if migration has already been run
	var count int
	err = db.QueryRow(`SELECT COUNT(*) FROM schema_migrations WHERE name = ?`, "convert_points_to_percentage").Scan(&count)
	if err != nil {
		return fmt.Errorf("check migration status: %w", err)
	}

	if count > 0 {
		// Migration already run
		return nil
	}

	// Run the migration
	if err := migratePointsToPercentage(db); err != nil {
		return err
	}

	// Mark migration as completed
	_, err = db.Exec(`INSERT INTO schema_migrations (name) VALUES (?)`, "convert_points_to_percentage")
	if err != nil {
		return fmt.Errorf("record migration: %w", err)
	}

	return nil
}

// migratePointsToPercentage converts test results from points to percentages.
// Each test has a scale (divisor) based on its running_number within its course.
// Test numbers 1, 2, 4, 5: divisor 60
// Test numbers 3, 6: divisor 30
// Test numbers outside 1-6: left unconverted with a warning
func migratePointsToPercentage(db *sql.DB) error {
	log.Println("Running migration: convert_points_to_percentage")

	// Get all test results that have a non-null points value
	rows, err := db.Query(`
		SELECT tr.id, tr.points, t.running_number
		FROM test_results tr
		JOIN test_registrations reg ON reg.id = tr.test_registration_id
		JOIN tests t ON t.id = reg.test_id
		WHERE tr.points IS NOT NULL
	`)
	if err != nil {
		return fmt.Errorf("query test results: %w", err)
	}
	defer rows.Close()

	var unconverted []string
	var converted int

	for rows.Next() {
		var id int64
		var points float64
		var testNum int

		if err := rows.Scan(&id, &points, &testNum); err != nil {
			log.Printf("Warning: failed to scan result row: %v", err)
			continue
		}

		// Determine divisor based on test number
		var divisor float64
		switch testNum {
		case 1, 2, 4, 5:
			divisor = 60
		case 3, 6:
			divisor = 30
		default:
			unconverted = append(unconverted, fmt.Sprintf("ID %d (test %d): unknown test number, skipped", id, testNum))
			continue
		}

		// Convert: percentage = (points / divisor) * 100
		percentage := (points / divisor) * 100

		// Check if result is outside 0-100 (data quality issue) - but still convert it
		if percentage < 0 || percentage > 100 {
			unconverted = append(unconverted, fmt.Sprintf("ID %d (test %d): converted to %.2f%% (points=%v / divisor=%v * 100) which is outside range 0-100 — data quality issue, but stored as calculated", id, testNum, percentage, points, divisor))
		}

		// Update the database with the converted value (even if outside 0-100)
		_, err := db.Exec(`UPDATE test_results SET points = ? WHERE id = ?`, percentage, id)
		if err != nil {
			log.Printf("Warning: failed to update result %d: %v", id, err)
			continue
		}

		converted++
	}

	if err := rows.Err(); err != nil {
		return fmt.Errorf("iterate results: %w", err)
	}

	log.Printf("Migration complete: converted %d test results to percentages", converted)

	if len(unconverted) > 0 {
		log.Println("Warning: The following test results were not converted (data quality issues):")
		for _, msg := range unconverted {
			log.Println("  - " + msg)
		}
	}

	return nil
}
