package db

import (
	"database/sql"
	"fmt"
	"log"
)

// TestScoreDivisor returns the divisor for converting points to percentage based on test running number.
// Tests 1, 2, 4, 5 are graded out of 60; tests 3 and 6 out of 30.
func TestScoreDivisor(runningNumber int) (divisor float64, known bool) {
	switch runningNumber {
	case 1, 2, 4, 5:
		return 60, true
	case 3, 6:
		return 30, true
	default:
		return 0, false
	}
}

// MigrateTestScores converts existing points values to percentages.
// This migration is idempotent - it only updates rows that need conversion.
func MigrateTestScores(db *sql.DB) error {
	log.Printf("Starting test score migration")

	// Check the current schema of test_results table
	rows, err := db.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		return fmt.Errorf("check test_results schema: %w", err)
	}

	var hasScoreCol bool
	var hasPointsCol bool
	for rows.Next() {
		var cid int
		var name, typ string
		if err := rows.Scan(&cid, &name, &typ); err != nil {
			continue
		}
		if name == "score" {
			hasScoreCol = true
		}
		if name == "points" && typ == "INTEGER" {
			hasPointsCol = true
		}
	}
	rows.Close()

	log.Printf("Schema check: has score column=%v, has points column=%v", hasScoreCol, hasPointsCol)

	// Case 1: Old database with 'points' INTEGER column but no 'score' column
	if !hasScoreCol && hasPointsCol {
		log.Printf("Migrating from old schema: adding 'score' column")
		_, err := db.Exec(`ALTER TABLE test_results ADD COLUMN score REAL`)
		if err != nil {
			return fmt.Errorf("add score column: %w", err)
		}
		hasScoreCol = true
	}

	if !hasScoreCol {
		log.Printf("No score column found - schema may be empty or already migrated")
		return nil
	}

	log.Printf("Starting test result score migration")

	var migratedCount int = 0
	var skippedNullCount int = 0
	var unknownTestCount int = 0
	var outOfRangeCount float64 = 0

	// Get all test results with their test running numbers
	rows2, err := db.Query(`
		SELECT tr.id, t.running_number, tr.score, tr.points
		FROM test_results tr
		JOIN test_registrations trg ON tr.test_registration_id = trg.id
		JOIN tests t ON trg.test_id = t.id
	`)
	if err != nil {
		return fmt.Errorf("query test results for migration: %w", err)
	}
	defer rows2.Close()

	for rows2.Next() {
		var id int64
		var runningNumber int
		var score *float64 // Use pointer for nullable float
		var points sql.NullInt64

		if err := rows2.Scan(&id, &runningNumber, &score, &points); err != nil {
			log.Printf("Error scanning row: %v", err)
			continue
		}

		// If score is already set and valid (0-100), skip it
		if score != nil && *score > 0 && *score <= 100 {
			continue
		}

		// Determine what data to migrate from
		var oldValue float64 = -1 // sentinel value indicating no valid old data

		if points.Valid && score == nil {
			oldValue = float64(points.Int64)
		} else if score != nil && *score > 100 {
			// Score column has old integer format (values > 100 are likely old points)
			oldValue = *score
		}

		if oldValue < 0 {
			// No old data to migrate - this is genuinely NULL and should stay NULL per spec requirement 3
			skippedNullCount++
			continue
		}

		// Get the divisor for this test's running number
		divisor, known := TestScoreDivisor(runningNumber)
		if !known {
			log.Printf("WARNING: test result %d has running_number=%d which is outside known scale (1-6)", id, runningNumber)
			unknownTestCount++
			continue
		}

		// Calculate the new percentage score
		newScore := oldValue / divisor * 100.0

		if newScore < 0 || newScore > 100 {
			log.Printf("WARNING: test result %d converted to %.2f%% which is outside valid range [0-100]", id, newScore)
			outOfRangeCount++
		}

		// Update the row with the migrated score only if we have valid old data to migrate
		var updateErr error
		if hasPointsCol && points.Valid {
			_, updateErr = db.Exec(`UPDATE test_results SET score = ? WHERE id = ?`, newScore, id)
			if updateErr != nil {
				log.Printf("Error updating test result %d: %v", id, updateErr)
			} else {
				migratedCount++
			}
		} else if score == nil && !hasPointsCol {
			// No old points column to migrate from and no existing score - skip per spec requirement 3
			continue
		}
	}

	log.Printf("Migration complete: migrated %d results, skipped NULL scores (no old data): %d", migratedCount, skippedNullCount)
	if unknownTestCount > 0 {
		log.Printf("WARNING: %d test results had running_number outside known scale (1-6)", unknownTestCount)
	}
	if outOfRangeCount > 0 {
		log.Printf("WARNING: %.2f converted scores were outside valid range [0-100]", outOfRangeCount)
	}

	return nil
}