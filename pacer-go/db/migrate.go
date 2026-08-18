package db

import (
	"database/sql"
	"fmt"
	"log"
)

// testScaleByRunningNumber maps a test's running number (1-indexed position
// within its course) to the points scale it was recorded on. Tests 1, 2, 4
// and 5 were out of 60; tests 3 and 6 out of 30.
var testScaleByRunningNumber = map[int]int{
	1: 60,
	2: 60,
	3: 30,
	4: 60,
	5: 60,
	6: 30,
}

// MigratePointsToPercentage performs the one-time conversion of stored test
// results from unscaled points to a 0-100 percentage.
//
// It is idempotent: it only acts while the legacy `points` column still
// exists on test_results, and drops that column when done.
func MigratePointsToPercentage(database *sql.DB) error {
	pointsExists, percentageExists, err := testResultColumns(database)
	if err != nil {
		return err
	}
	if !pointsExists {
		return nil // nothing to do (fresh or already-migrated database)
	}

	tx, err := database.Begin()
	if err != nil {
		return fmt.Errorf("begin migration: %w", err)
	}
	defer tx.Rollback()

	if !percentageExists {
		if _, err := tx.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`); err != nil {
			return fmt.Errorf("add percentage column: %w", err)
		}
	}

	// Convert only rows whose test has a known scale (running numbers 1-6).
	// Values outside 0-100 are intentionally NOT clamped — they are stored as
	// computed and surfaced as warnings below so they can be reviewed by hand.
	if _, err := tx.Exec(`
		UPDATE test_results
		SET percentage = points * 100.0 /
		    (SELECT
		        CASE WHEN t.running_number IN (3, 6) THEN 30 ELSE 60 END
		        FROM test_registrations r
		        JOIN tests t ON t.id = r.test_id
		        WHERE r.id = test_results.test_registration_id)
		WHERE points IS NOT NULL
		  AND (SELECT t.running_number
		        FROM test_registrations r
		        JOIN tests t ON t.id = r.test_id
		        WHERE r.id = test_results.test_registration_id)
		      BETWEEN 1 AND 6
	`); err != nil {
		return fmt.Errorf("convert points to percentage: %w", err)
	}

	// Warn about rows that could not be converted (unmapped test number).
	rows, err := tx.Query(`
		SELECT res.id, res.points, COALESCE(t.running_number, -1)
		FROM test_results res
		LEFT JOIN test_registrations r ON r.id = res.test_registration_id
		LEFT JOIN tests t ON t.id = r.test_id
		WHERE res.points IS NOT NULL
		  AND (t.running_number IS NULL OR t.running_number NOT BETWEEN 1 AND 6)
	`)
	if err == nil {
		defer rows.Close()
		for rows.Next() {
			var id int64
			var points int64
			var runningNumber int
			if err := rows.Scan(&id, &points, &runningNumber); err == nil {
				log.Printf("WARNING: test_results.id=%d has %d points on an unmapped test (running_number=%d); left unconverted, review by hand", id, points, runningNumber)
			}
		}
	}

	// Warn about converted values outside 0-100 (unclamped data-quality issues).
	rows2, err := tx.Query(`
		SELECT id, percentage FROM test_results
		WHERE percentage < 0 OR percentage > 100
	`)
	if err == nil {
		defer rows2.Close()
		for rows2.Next() {
			var id int64
			var percentage float64
			if err := rows2.Scan(&id, &percentage); err == nil {
				log.Printf("WARNING: test_results.id=%d converts to %.2f%%, outside 0-100; not clamped, review by hand", id, percentage)
			}
		}
	}

	if _, err := tx.Exec(`ALTER TABLE test_results DROP COLUMN points`); err != nil {
		return fmt.Errorf("drop legacy points column: %w", err)
	}

	if err := tx.Commit(); err != nil {
		return fmt.Errorf("commit migration: %w", err)
	}

	log.Printf("Migrated test_results from unscaled points to 0-100 percentage")
	return nil
}

// testResultColumns reports whether the legacy `points` column and/or the new
// `percentage` column exist on test_results.
func testResultColumns(database *sql.DB) (points bool, percentage bool, err error) {
	rows, err := database.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		return false, false, fmt.Errorf("inspect test_results: %w", err)
	}
	defer rows.Close()

	for rows.Next() {
		var cid, notnull, pk int
		var name, ctype string
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &ctype, &notnull, &dflt, &pk); err != nil {
			return false, false, fmt.Errorf("inspect test_results: %w", err)
		}
		switch name {
		case "points":
			points = true
		case "percentage":
			percentage = true
		}
	}
	if err := rows.Err(); err != nil {
		return false, false, err
	}
	return points, percentage, nil
}
