package db

import (
	"database/sql"
	"fmt"
	"log"
)

// pointsToScoreDivisor returns the divisor for converting points to percentage
// based on the test's running number (1-indexed position in course).
func pointsToScoreDivisor(runningNumber int) (int, bool) {
	switch runningNumber {
	case 1, 2, 4, 5:
		return 60, true
	case 3, 6:
		return 30, true
	default:
		return 0, false // unknown test number - should not be converted
	}
}

// columnExists checks if a column exists in the test_results table.
func columnExists(db *sql.DB, columnName string) (bool, error) {
	var count int
	err := db.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = ?`, columnName).Scan(&count)
	if err != nil {
		return false, err
	}
	return count > 0, nil
}

// RunMigrations applies all pending migrations.
func RunMigrations(database *sql.DB) error {
	if err := runPointsToScoreMigration(database); err != nil {
		return fmt.Errorf("points-to-score migration: %w", err)
	}
	return nil
}

// runPointsToScoreMigration handles the points -> score conversion.
// It renames the column if needed and converts existing values to percentages.
func runPointsToScoreMigration(database *sql.DB) error {
	hasPoints, err := columnExists(database, "points")
	if err != nil {
		return fmt.Errorf("check for points column: %w", err)
	}

	hasScore, err := columnExists(database, "score")
	if err != nil {
		return fmt.Errorf("check for score column: %w", err)
	}

	// Case 1: Old database with 'points' column but no 'score' column
	// Need to rename points->score and convert values
	if hasPoints && !hasScore {
		log.Println("Migrating from 'points' to 'score' column...")
		return migrateFromPoints(database)
	}

	// Case 2: New database with 'score' column already exists
	// Just check if any migration is needed for existing data
	if hasScore {
		log.Println("Schema already has 'score' column, checking if conversion needed...")
		return convertExistingScores(database)
	}

	log.Println("No migration needed - no points or score columns found")
	return nil
}

// migrateFromPoints handles the case where old database has 'points' column.
func migrateFromPoints(database *sql.DB) error {
	log.Println("Renaming points column to score and converting values...")

	// Rename the column from points to score (SQLite 3.25.0+ supports RENAME COLUMN)
	_, err := database.Exec(`ALTER TABLE test_results RENAME COLUMN points TO score`)
	if err != nil {
		return fmt.Errorf("rename column: %w", err)
	}

	log.Println("Column renamed from 'points' to 'score', now converting values...")
	return convertExistingScores(database)
}

// convertExistingScores converts integer point values to percentages.
// This handles both old points data and checks for any unconverted scores.
func convertExistingScores(database *sql.DB) error {
	// Find all results with integer score values (could be old points or unmigrated percentages)
	rows, err := database.Query(`
		SELECT tr.id, CAST(tr.score AS INTEGER), t.running_number
		FROM test_results tr
		JOIN test_registrations trg ON tr.test_registration_id = trg.id
		JOIN tests t ON trg.test_id = t.id
		WHERE tr.score IS NOT NULL AND CAST(tr.score AS INTEGER) = tr.score
	`)
	if err != nil {
		return fmt.Errorf("query for migration: %w", err)
	}
	defer rows.Close()

	migratedCount := 0
	var skippedRows []int64
	var outOfRangeRows []int64

	for rows.Next() {
		var resultID int64
		var scoreInt int
		var runningNumber int
		if err := rows.Scan(&resultID, &scoreInt, &runningNumber); err != nil {
			log.Printf("Warning: failed to scan row: %v", err)
			continue
		}

		// Check if this is old points data or already a percentage
		// Old points are integers that represent raw scores (like 45, 24, etc.)
		// New percentages could also be integers but should be in range 0-100

		// Get the divisor for this test number
		divisor, ok := pointsToScoreDivisor(runningNumber)
		if !ok {
			log.Printf("WARNING: Test result ID %d has test running_number=%d outside 1-6 range", resultID, runningNumber)
			skippedRows = append(skippedRows, resultID)
			continue
		}

		// Calculate what the percentage would be if this is old points data
		newScore := float64(scoreInt) * 100.0 / float64(divisor)

		// Check if the new score is within valid range
		if newScore < 0 || newScore > 100 {
			log.Printf("WARNING: Test result ID %d converts to %.2f which is outside 0-100 range (original value: %d, test #%d, divisor: %d)",
				resultID, newScore, scoreInt, runningNumber, divisor)
			outOfRangeRows = append(outOfRangeRows, resultID)
			continue
		}

		// Update the score to percentage
		if _, err := database.Exec(`UPDATE test_results SET score = ? WHERE id = ?`, newScore, resultID); err != nil {
			log.Printf("Warning: failed to migrate result ID %d: %v", resultID, err)
			continue
		}

		migratedCount++
	}

	if len(skippedRows) > 0 {
		log.Printf("Migration complete: %d rows converted to percentage, %d rows skipped (unknown test number)", migratedCount, len(skippedRows))
		log.Printf("WARNING: Skipped result IDs that may need manual review: %v", skippedRows)
	} else if len(outOfRangeRows) > 0 {
		log.Printf("Migration complete: %d rows converted to percentage, %d rows flagged as data quality issues (score outside valid range)", migratedCount, len(outOfRangeRows))
		log.Printf("WARNING: Results with out-of-range scores: %v", outOfRangeRows)
	} else if migratedCount > 0 {
		log.Printf("Migration complete: %d rows converted from points to percentage", migratedCount)
	}

	return nil
}