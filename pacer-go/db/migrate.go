package db

import (
	"database/sql"
	"fmt"
	"log"
	"math"
)

// testScoreDivisor returns the historical points scale for a test by its
// position within its course. Tests 1, 2, 4 and 5 were graded out of 60
// points; tests 3 and 6 out of 30. Any other position has no known scale.
func testScoreDivisor(testNum int) (int, bool) {
	switch testNum {
	case 1, 2, 4, 5:
		return 60, true
	case 3, 6:
		return 30, true
	default:
		return 0, false
	}
}

// testResultColumns returns the set of column names currently present on the
// test_results table.
func testResultColumns(database *sql.DB) (map[string]bool, error) {
	rows, err := database.Query(`PRAGMA table_info(test_results)`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	cols := make(map[string]bool)
	for rows.Next() {
		var cid, notnull, pk int
		var name, ctype string
		var dflt sql.NullString
		if err := rows.Scan(&cid, &name, &ctype, &notnull, &dflt, &pk); err != nil {
			return nil, err
		}
		cols[name] = true
	}
	return cols, rows.Err()
}

// MigrateTestResultPercentages converts legacy test result scores from raw
// points (per-test scale) to 0-100 percentages.
//
// Historical scale: tests 1, 2, 4, 5 out of 60; tests 3, 6 out of 30. Each
// existing score is converted with points / divisor * 100. Results without a
// recorded score stay NULL, results on a test number outside 1-6 have no known
// scale and are copied over unconverted, and conversions that land outside
// 0-100 are stored as computed (never clamped). Both exceptional cases are
// printed to the log, naming the affected rows, for review by hand.
//
// The migration is safe to run repeatedly: once the legacy "points" column has
// been replaced by "percentage" it is a no-op, and within a partial run only
// rows that have not yet been converted are touched.
func MigrateTestResultPercentages(database *sql.DB) error {
	cols, err := testResultColumns(database)
	if err != nil {
		return fmt.Errorf("inspect test_results columns: %w", err)
	}
	if !cols["points"] {
		return nil // already migrated (or fresh schema) — nothing to do
	}

	if !cols["percentage"] {
		if _, err := database.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`); err != nil {
			return fmt.Errorf("add percentage column: %w", err)
		}
	}

	rows, err := database.Query(`
		SELECT res.id, res.points, t.running_number
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.points IS NOT NULL AND res.percentage IS NULL`)
	if err != nil {
		return fmt.Errorf("read legacy test results: %w", err)
	}
	defer rows.Close()

	converted := 0
	for rows.Next() {
		var id int64
		var points int64
		var testNum int
		if err := rows.Scan(&id, &points, &testNum); err != nil {
			return fmt.Errorf("scan legacy test result: %w", err)
		}

		divisor, known := testScoreDivisor(testNum)
		var pct float64
		if !known {
			// No known scale: leave unconverted and surface for review.
			pct = float64(points)
			log.Printf("migration: test result %d (test %d) has no known scale; left unconverted (stored %v)", id, testNum, points)
		} else {
			pct = math.Round(float64(points)/float64(divisor)*100*100) / 100
			if pct < 0 || pct > 100 {
				log.Printf("migration: test result %d (test %d) converts to %v, outside 0-100; stored as computed for review", id, testNum, pct)
			}
		}

		if _, err := database.Exec(`UPDATE test_results SET percentage = ? WHERE id = ?`, pct, id); err != nil {
			return fmt.Errorf("convert test result %d: %w", id, err)
		}
		converted++
	}
	if err := rows.Err(); err != nil {
		return fmt.Errorf("read legacy test results: %w", err)
	}

	if _, err := database.Exec(`ALTER TABLE test_results DROP COLUMN points`); err != nil {
		return fmt.Errorf("drop points column: %w", err)
	}

	log.Printf("migration: converted %d test result(s) from points to percentage", converted)
	return nil
}
