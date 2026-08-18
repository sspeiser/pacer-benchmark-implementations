package db

import (
	"context"
	"database/sql"
	"log"
)

// testScales maps a test's running number (its position within the course)
// to the scale its historical points scores were out of.
var testScales = []struct {
	RunningNumber int
	Divisor       int
}{
	{1, 60}, {2, 60}, {3, 30}, {4, 60}, {5, 60}, {6, 30},
}

// MigratePointsToPercentage converts the legacy unscaled "points" scores in
// test_results into percentage scores (0-100) stored in a new "percentage"
// column. It is safe to run on every startup: if the "percentage" column
// already exists, the migration has already run and it is a no-op.
//
// Rows whose test has no known scale (running number outside 1-6) are left
// unconverted, and rows that convert to a value outside 0-100 are stored as
// computed (not clamped). Both cases are surfaced as warnings for manual
// review.
func MigratePointsToPercentage(database *sql.DB) {
	ctx := context.Background()

	var hasPercentage int
	if err := database.QueryRowContext(ctx,
		`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'percentage'`,
	).Scan(&hasPercentage); err != nil {
		log.Printf("migration: cannot inspect test_results: %v", err)
		return
	}
	if hasPercentage > 0 {
		return // already migrated
	}

	if _, err := database.ExecContext(ctx, "ALTER TABLE test_results ADD COLUMN percentage REAL"); err != nil {
		log.Printf("migration: adding percentage column: %v", err)
		return
	}

	for _, scale := range testScales {
		if _, err := database.ExecContext(ctx, `
			UPDATE test_results
			SET percentage = points * 100.0 / ?
			WHERE points IS NOT NULL
			  AND test_registration_id IN (
				SELECT tr.id
				FROM test_registrations tr
				JOIN tests t ON t.id = tr.test_id
				WHERE t.running_number = ?)`, scale.Divisor, scale.RunningNumber); err != nil {
			log.Printf("migration: converting scores for test %d: %v", scale.RunningNumber, err)
		}
	}

	// Surface rows left unconverted because their test has no known scale.
	rows, err := database.QueryContext(ctx, `
		SELECT res.id, tr.id, t.id, t.running_number, res.points
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.points IS NOT NULL
		  AND (t.running_number < 1 OR t.running_number > 6)`)
	if err == nil {
		for rows.Next() {
			var resID, trID, testID int64
			var runningNumber int
			var points int
			if err := rows.Scan(&resID, &trID, &testID, &runningNumber, &points); err == nil {
				log.Printf("migration WARNING: test_results %d (registration %d, test %d, test number %d): points %d left unconverted — no known scale for this test number",
					resID, trID, testID, runningNumber, points)
			}
		}
		rows.Close()
	}

	// Surface rows whose converted score falls outside 0-100. Stored as
	// computed (no clamping) — this is data to review by hand.
	rows2, err := database.QueryContext(ctx, `
		SELECT res.id, tr.id, t.running_number, res.points, res.percentage
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.percentage IS NOT NULL
		  AND (res.percentage < 0 OR res.percentage > 100)`)
	if err == nil {
		for rows2.Next() {
			var resID, trID int64
			var runningNumber, points int
			var percentage float64
			if err := rows2.Scan(&resID, &trID, &runningNumber, &points, &percentage); err == nil {
				log.Printf("migration WARNING: test_results %d (registration %d, test number %d): points %d converted to %.2f%%, outside the 0-100 range — stored as-is for manual review",
					resID, trID, runningNumber, points, percentage)
			}
		}
		rows2.Close()
	}

	if _, err := database.ExecContext(ctx, "ALTER TABLE test_results DROP COLUMN points"); err != nil {
		log.Printf("migration: keeping legacy points column (%v)", err)
	} else {
		log.Printf("migration: test_results points converted to percentage")
	}
}
