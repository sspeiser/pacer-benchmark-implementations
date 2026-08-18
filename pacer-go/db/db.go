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

	if err := migratePointsToPercentage(database); err != nil {
		return nil, fmt.Errorf("migrate points to percentage: %w", err)
	}

	database.SetMaxOpenConns(10)

	DB = database
	log.Printf("Database opened: %s", path)
	return database, nil
}

// testNumberDivisor returns the scale divisor for a test's running number
// (tests 1, 2, 4, 5 were graded out of 60; tests 3 and 6 out of 30).
// Tests outside 1-6 have no known scale and return 0.
func testNumberDivisor(runningNumber int) int {
	switch runningNumber {
	case 1, 2, 4, 5:
		return 60
	case 3, 6:
		return 30
	default:
		return 0
	}
}

// migratePointsToPercentage converts legacy unscaled test-result points to a
// 0-100 percentage, dividing by the scale of the test the result belongs to.
// Results whose test has no known scale are left unconverted and their rows
// are logged for manual review; conversions landing outside 0-100 are stored
// as-is (clamping would destroy the evidence of a bad score) and also logged.
// The migration is idempotent: it only runs while the legacy points column
// still exists.
func migratePointsToPercentage(database *sql.DB) error {
	var hasPoints int
	if err := database.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'points'`).Scan(&hasPoints); err != nil {
		return err
	}
	if hasPoints == 0 {
		return nil
	}

	var hasPercentage int
	if err := database.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'percentage'`).Scan(&hasPercentage); err != nil {
		return err
	}
	if hasPercentage > 0 {
		// Already converted in a previous run; just drop the leftover legacy column.
		_, err := database.Exec(`ALTER TABLE test_results DROP COLUMN points`)
		return err
	}

	tx, err := database.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()

	if _, err := tx.Exec(`ALTER TABLE test_results ADD COLUMN percentage REAL`); err != nil {
		return err
	}

	// Convert row by row so each special case can be handled and surfaced.
	rows, err := tx.Query(`
		SELECT r.id, r.points, COALESCE(t.running_number, -1)
		FROM test_results r
		JOIN test_registrations tr ON tr.id = r.test_registration_id
		LEFT JOIN tests t ON t.id = tr.test_id
		WHERE r.points IS NOT NULL`)
	if err != nil {
		return err
	}
	for rows.Next() {
		var resultID, points, runningNumber int
		if rows.Scan(&resultID, &points, &runningNumber) != nil {
			rows.Close()
			return rows.Err()
		}
		divisor := testNumberDivisor(runningNumber)
		if divisor == 0 {
			log.Printf("WARNING: test result %d (points=%d) belongs to a test with no known scale (running_number=%d); left unconverted for manual review", resultID, points, runningNumber)
			continue
		}
		percentage := float64(points) * 100.0 / float64(divisor)
		if percentage < 0 || percentage > 100 {
			// Not clamped on purpose: the out-of-range value is evidence of a
			// score that was never on the scale it claims.
			log.Printf("WARNING: test result %d (points=%d) converts to %v, outside 0-100; stored as-is for manual review", resultID, points, percentage)
		}
		if _, err := tx.Exec(`UPDATE test_results SET percentage = ? WHERE id = ?`, percentage, resultID); err != nil {
			rows.Close()
			return err
		}
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	rows.Close()

	if _, err := tx.Exec(`ALTER TABLE test_results DROP COLUMN points`); err != nil {
		return err
	}
	return tx.Commit()
}
