package db

import (
	"database/sql"
	"fmt"
	"log"
)

// migratePointsToPercentage converts stored test scores from raw points to percentages.
// It is idempotent — safe to run multiple times and on databases that are already migrated.
func migratePointsToPercentage(database *sql.DB) error {
	// Check whether migration is needed by inspecting the column type of an existing integer value.
	var hasOldSchema bool
	err := database.QueryRow(`
		SELECT typeof(points) = 'integer' FROM test_results WHERE points IS NOT NULL LIMIT 1
	`).Scan(&hasOldSchema)
	if err != nil && err != sql.ErrNoRows {
		return fmt.Errorf("check migration state: %w", err)
	}

	if !hasOldSchema {
		// Either no rows or already converted (all scores are real/null) — nothing to do.
		log.Println("Migration points→percentage: not needed (no integer scores found).")
		return nil
	}

	// Load all test results that have integer points and need conversion.
	rows, err := database.Query(`
		SELECT tr.id, tr.points, t.running_number
		FROM test_results tr
		JOIN test_registrations tre ON tre.id = tr.test_registration_id
		JOIN tests t ON t.id = tre.test_id
		WHERE typeof(tr.points) = 'integer'`)
	if err != nil {
		return fmt.Errorf("query results for migration: %w", err)
	}
	defer rows.Close()

	divisors := map[int]int{1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

	for rows.Next() {
		var resultID int64
		var points int
		var runningNum int
		if err := rows.Scan(&resultID, &points, &runningNum); err != nil {
			return fmt.Errorf("scan row %d: %w", resultID, err)
		}

		divisor, known := divisors[runningNum]
		if !known {
			log.Printf("Migration warning: result ID %d references test running_number %d with no known scale — left unconverted.", resultID, runningNum)
			continue
		}

		percentage := float64(points) / float64(divisor) * 100.0

		// Check if the original points were out of range for the scale (meaning score was invalid).
		if percentage < 0 || percentage > 100 {
			log.Printf("Migration warning: result ID %d converts to %.2f%% (out of 0-100 range) — stored as-is, data quality issue.", resultID, percentage)
			// Still store it without clamping (spec requirement).
		}

		_, err := database.Exec(`UPDATE test_results SET points = CAST(? AS REAL) WHERE id = ?`, percentage, resultID)
		if err != nil {
			return fmt.Errorf("update result %d: %w", resultID, err)
		}
	}
	if err := rows.Err(); err != nil {
		return fmt.Errorf("row iteration error: %w", err)
	}

	log.Println("Migration points→percentage: complete.")
	return nil
}
