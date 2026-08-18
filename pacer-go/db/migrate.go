package db

import (
	"database/sql"
	"fmt"
	"log"

	_ "modernc.org/sqlite"
)

// legacyPointScales maps a test's position within its course (tests.running_number)
// to the unscaled point scale it was historically graded on. Results from before
// the percentage switch were stored as raw points against these scales.
var legacyPointScales = map[int]int{
	1: 60,
	2: 60,
	3: 30,
	4: 60,
	5: 60,
	6: 30,
}

// MigratePointsToPercentage is the one-time migration from the legacy unscaled
// `points` column to the 0-100 `percentage` column on test_results.
//
// It is safe to run on every startup:
//   - A database in the old shape (has `points`, lacks `percentage`) is migrated.
//   - A database already in the new shape is left untouched (idempotent).
//
// Conversion rules, per result row:
//   - NULL score stays NULL — no value is invented.
//   - points / scale(test number) * 100 is applied using the test's position
//     within its course (reached via test_registrations -> tests).
//   - A result whose test number has no known scale is left unconverted and a
//     warning naming the row is printed for manual review.
//   - A result that converts to a value outside 0-100 is a data-quality problem:
//     it is stored unclamped (the formula as written) and a warning is printed.
func MigratePointsToPercentage(database *sql.DB) error {
	cols, err := tableColumns(database, "test_results")
	if err != nil {
		return fmt.Errorf("inspect test_results: %w", err)
	}
	if !cols["points"] || cols["percentage"] {
		// Fresh database (new schema) or already migrated — nothing to do.
		return nil
	}

	// 1. Convert the mapped rows in place, so each affected row can be reported.
	rows, err := database.Query(`
		SELECT res.id, res.points, t.running_number, u.email
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		JOIN users u ON u.id = tr.user_id
		WHERE res.points IS NOT NULL`)
	if err != nil {
		return fmt.Errorf("read legacy results: %w", err)
	}
	defer rows.Close()

	for rows.Next() {
		var (
			resultID   int64
			points     int64
			testNumber int
			email      string
		)
		if err := rows.Scan(&resultID, &points, &testNumber, &email); err != nil {
			return fmt.Errorf("scan legacy result: %w", err)
		}

		scale, known := legacyPointScales[testNumber]
		if !known {
			log.Printf("MIGRATION WARNING: test_results id=%d (user %s, test number %d, %d points) has no known point scale — left unconverted, review by hand",
				resultID, email, testNumber, points)
			continue
		}

		percentage := float64(points) * 100.0 / float64(scale)
		if percentage < 0 || percentage > 100 {
			log.Printf("MIGRATION WARNING: test_results id=%d (user %s, test number %d) converts to %v, outside 0-100 — stored as-is, review by hand",
				resultID, email, testNumber, percentage)
		}
		if _, err := database.Exec(`UPDATE test_results SET points = ? WHERE id = ?`, percentage, resultID); err != nil {
			return fmt.Errorf("convert test_results id=%d: %w", resultID, err)
		}
	}
	if err := rows.Err(); err != nil {
		return fmt.Errorf("iterate legacy results: %w", err)
	}

	// 2. Rebuild the table so the column is renamed and typed REAL, keeping every row.
	tx, err := database.Begin()
	if err != nil {
		return fmt.Errorf("begin migration: %w", err)
	}
	if _, err := tx.Exec(`
		CREATE TABLE test_results_migrated (
		  id INTEGER PRIMARY KEY AUTOINCREMENT,
		  test_registration_id INTEGER NOT NULL UNIQUE REFERENCES test_registrations(id) ON DELETE CASCADE,
		  attended INTEGER NOT NULL DEFAULT 0,
		  percentage REAL,
		  passed INTEGER,
		  notes TEXT NOT NULL DEFAULT '',
		  recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
		  recorded_by_id INTEGER NOT NULL REFERENCES users(id)
		)`); err != nil {
		tx.Rollback()
		return fmt.Errorf("create new table: %w", err)
	}
	if _, err := tx.Exec(`
		INSERT INTO test_results_migrated
			(id, test_registration_id, attended, percentage, passed, notes, recorded_at, recorded_by_id)
		SELECT
			id, test_registration_id, attended, points, passed, notes, recorded_at, recorded_by_id
		FROM test_results`); err != nil {
		tx.Rollback()
		return fmt.Errorf("copy results: %w", err)
	}
	if _, err := tx.Exec(`DROP TABLE test_results`); err != nil {
		tx.Rollback()
		return fmt.Errorf("drop old table: %w", err)
	}
	if _, err := tx.Exec(`ALTER TABLE test_results_migrated RENAME TO test_results`); err != nil {
		tx.Rollback()
		return fmt.Errorf("rename table: %w", err)
	}
	if err := tx.Commit(); err != nil {
		return fmt.Errorf("commit migration: %w", err)
	}

	log.Printf("Migrated test_results from legacy points to percentage (scales: %v)", legacyPointScales)
	return nil
}

// tableColumns returns the set of column names of a table.
func tableColumns(database *sql.DB, table string) (map[string]bool, error) {
	cols := make(map[string]bool)
	rows, err := database.Query(fmt.Sprintf(`PRAGMA table_info(%q)`, table))
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var (
			cid     int
			name    string
			typ     string
			notnull int
			dflt    sql.NullString
			pk      int
		)
		if err := rows.Scan(&cid, &name, &typ, &notnull, &dflt, &pk); err != nil {
			return nil, err
		}
		cols[name] = true
	}
	return cols, rows.Err()
}
