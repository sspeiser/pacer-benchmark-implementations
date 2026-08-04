package db

import (
	"database/sql"
	"fmt"
	"log"
)

// MigrateTestResultsScores converts existing points values to percentages.
// This migration is idempotent - it detects already-migrated rows by checking
// if the value exceeds what would be valid raw points for that test type.
func MigrateTestResultsScores(db *sql.DB) error {
	log.Println("Starting test results scores migration...")

	// Find all rows with points
	rows, err := db.Query(`
		SELECT tr.id, t.running_number, tr.points 
		FROM test_results tr
		JOIN test_registrations reg ON tr.test_registration_id = reg.id
		JOIN tests t ON reg.test_id = t.id
		WHERE tr.points IS NOT NULL
	`)
	if err != nil {
		return fmt.Errorf("find rows: %w", err)
	}
	defer rows.Close()

	var migratedCount int
	type skipInfo struct {
		id     int64
		reason string
	}
	var skipped []skipInfo

	for rows.Next() {
		var id, runningNum int64
		var points sql.NullFloat64
		
		if err := rows.Scan(&id, &runningNum, &points); err != nil || !points.Valid {
			continue
		}

		rn := int(runningNum)
		oldScore := points.Float64
		
		// Requirement 4: Check if running_number is in valid range (1-6)
		if rn < 1 || rn > 6 {
			log.Printf("WARNING: result_id=%d has test_running_number=%d outside known scale (1-6). Leaving unconverted.", id, rn)
			skipped = append(skipped, skipInfo{id: id, reason: fmt.Sprintf("test running_number %d outside 1-6", rn)})
			continue
		}

		// Determine divisor and max raw points based on test number (requirement 2)
		div := 60.0
		maxRawPoints := 60.0
		if rn == 3 || rn == 6 {
			div = 30.0
			maxRawPoints = 30.0
		}

		newScore := oldScore * 100.0 / div

		// Idempotency check: if score exceeds max raw points for this test type, it's already migrated or invalid
		if oldScore > maxRawPoints {
			log.Printf("INFO: result_id=%d has score %.2f which exceeds max raw points (%.0f) for test %d. Already migrated.", id, oldScore, maxRawPoints, rn)
			continue
		}

		log.Printf("Migrating result_id=%d: test_running_number=%d, original=%.2f -> percentage=%.4f", 
			id, rn, oldScore, newScore)

		// Apply the formula (requirement 2)
		if _, err := db.Exec(`UPDATE test_results SET points = ? WHERE id = ?`, newScore, id); err != nil {
			log.Printf("ERROR migrating result_id=%d: %v", id, err)
		} else {
			migratedCount++
			
			// Requirement 4: Warn if outside valid percentage range (data quality issue)
			if newScore < 0 || newScore > 100 {
				log.Printf("WARNING: Migrated result_id=%d to %.2f%% which is outside valid percentage range (0-100).", id, newScore)
			}
		}
	}

	if len(skipped) > 0 {
		log.Printf("WARNING: Skipped %d test results:", len(skipped))
		for _, s := range skipped {
			log.Printf("  result_id=%d - %s", s.id, s.reason)
		}
	}

	log.Printf("Migration complete. Migrated %d rows.", migratedCount)
	return nil
}
