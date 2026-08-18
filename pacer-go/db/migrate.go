package db

import (
	"database/sql"
	"fmt"
	"log"
)

// migrationPointsToPercentage is the marker name recorded in schema_migrations
// once the one-time points→percentage migration has been applied.
const migrationPointsToPercentage = "points_to_percentage"

// MigratePointsToPercentage converts the historical unscaled "points" column on
// test_results into a 0-100 "percentage" column. Tests were graded out of:
//
//	test 1, 2, 4, 5 → 60 points; test 3, 6 → 30 points.
//
// "Test number" is the test's running_number within its course, reached via
// test_results → test_registrations → tests. The migration is idempotent: it is
// recorded in schema_migrations and a database that already has the percentage
// column (fresh or already migrated) is left untouched.
func MigratePointsToPercentage(database *sql.DB) error {
	// Already applied? (Missing marker table means this is the first run.)
	var applied int
	err := database.QueryRow(`SELECT COUNT(*) FROM schema_migrations WHERE name = ?`,
		migrationPointsToPercentage).Scan(&applied)
	if err == nil && applied > 0 {
		return nil
	}

	tx, err := database.Begin()
	if err != nil {
		return fmt.Errorf("begin migration: %w", err)
	}
	defer tx.Rollback()

	if _, err := tx.Exec(`
		CREATE TABLE IF NOT EXISTS schema_migrations (
			name TEXT PRIMARY KEY,
			applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
		)`); err != nil {
		return fmt.Errorf("create schema_migrations: %w", err)
	}

	// Detect whether the table still carries the old "points" column.
	var hasOldColumn int
	if err := tx.QueryRow(`SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'points'`).Scan(&hasOldColumn); err != nil {
		return fmt.Errorf("inspect test_results: %w", err)
	}

	if hasOldColumn > 0 {
		// SQLite cannot change a column type in place, so rebuild the table
		// with a percentage REAL column, carrying all rows over.
		steps := []string{
			`CREATE TABLE test_results_new (
				id INTEGER PRIMARY KEY AUTOINCREMENT,
				test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id) ON DELETE CASCADE,
				attended INTEGER NOT NULL DEFAULT 0,
				percentage REAL,
				passed INTEGER,
				notes TEXT NOT NULL DEFAULT '',
				recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
				recorded_by_id INTEGER NOT NULL REFERENCES users(id)
			)`,
			`INSERT INTO test_results_new (id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id)
				SELECT id, test_registration_id, attended, points, passed, notes, recorded_at, recorded_by_id
				FROM test_results`,
			`DROP TABLE test_results`,
			`ALTER TABLE test_results_new RENAME TO test_results`,
		}
		for _, step := range steps {
			if _, err := tx.Exec(step); err != nil {
				return fmt.Errorf("rebuild test_results: %w", err)
			}
		}

		// Convert each existing score. Nulls stay null. Results whose test
		// number has no known scale are left unconverted (not guessed) and
		// surfaced for manual review; conversions that fall outside 0-100 are
		// stored unclamped (clamping would destroy the evidence of a bad score)
		// and surfaced the same way.
		type oldResult struct {
			id            int64
			points        float64
			runningNumber sql.NullInt64
			testTitle     sql.NullString
			email         sql.NullString
		}
		rows, err := tx.Query(`
			SELECT res.id, res.percentage, t.running_number, t.title, u.email
			FROM test_results res
			JOIN test_registrations tr ON tr.id = res.test_registration_id
			LEFT JOIN tests t ON t.id = tr.test_id
			LEFT JOIN users u ON u.id = tr.user_id
			WHERE res.percentage IS NOT NULL`)
		if err != nil {
			return fmt.Errorf("load test_results: %w", err)
		}
		var results []oldResult
		for rows.Next() {
			var r oldResult
			if err := rows.Scan(&r.id, &r.points, &r.runningNumber, &r.testTitle, &r.email); err != nil {
				rows.Close()
				return fmt.Errorf("scan test_results: %w", err)
			}
			results = append(results, r)
		}
		rows.Close()
		if err := rows.Err(); err != nil {
			return fmt.Errorf("load test_results: %w", err)
		}

		for _, r := range results {
			divisor, known := divisorForTest(r.runningNumber)
			if !known {
				log.Printf("WARNING: test_results id=%d (user=%s, test %d %q): score %v has no known scale for this test number — left unconverted for manual review",
					r.id, r.email.String, r.runningNumber.Int64, r.testTitle.String, r.points)
				continue
			}
			percentage := r.points * 100.0 / float64(divisor)
			if _, err := tx.Exec(`UPDATE test_results SET percentage = ? WHERE id = ?`, percentage, r.id); err != nil {
				return fmt.Errorf("convert test_results id=%d: %w", r.id, err)
			}
			if percentage < 0 || percentage > 100 {
				log.Printf("WARNING: test_results id=%d (user=%s, test %d %q): %v points converted to %v, outside 0-100 — stored unclamped for manual review",
					r.id, r.email.String, r.runningNumber.Int64, r.testTitle.String, r.points, percentage)
			}
		}
	}

	if _, err := tx.Exec(`INSERT INTO schema_migrations (name) VALUES (?)`, migrationPointsToPercentage); err != nil {
		return fmt.Errorf("record migration: %w", err)
	}
	if err := tx.Commit(); err != nil {
		return fmt.Errorf("commit migration: %w", err)
	}
	log.Printf("Migration %s applied", migrationPointsToPercentage)
	return nil
}

// divisorForTest returns the historical grading scale for a test's running
// number (its position within the course).
func divisorForTest(n sql.NullInt64) (int, bool) {
	if !n.Valid {
		return 0, false
	}
	switch int(n.Int64) {
	case 1, 2, 4, 5:
		return 60, true
	case 3, 6:
		return 30, true
	}
	return 0, false
}
