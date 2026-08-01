package db

import (
	"database/sql"
	"fmt"
	"log"
)

// migrateTestResults converts legacy integer test-result "points" into a
// percentage (0-100) column. It is safe to run against a database that already
// holds results in the old shape (the normal case) and is idempotent: once the
// points column has been renamed and the values converted, later runs are no-ops.
//
// The per-test scale is implied by the test's position within its course:
//
//	1, 2, 4, 5 → out of 60
//	3, 6       → out of 30
//
// Results whose test falls outside 1-6 have no known scale and are left
// unconverted with a printed warning. Results that convert to a value outside
// 0-100 indicate a score that was never on its claimed scale; they are stored as
// computed (never clamped) and surfaced the same way.
func migrateTestResults(db *sql.DB) error {
	// Early exit: this database has already been migrated.
	var userVersion int
	if err := db.QueryRow(`PRAGMA user_version`).Scan(&userVersion); err != nil {
		return fmt.Errorf("read user_version: %w", err)
	}
	if userVersion >= 1 {
		return nil
	}

	cols, err := tableColumns(db, "test_results")
	if err != nil {
		return err
	}

	tx, err := db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()

	if cols["points"] {
		if _, err := tx.Exec(`ALTER TABLE test_results RENAME COLUMN points TO percentage`); err != nil {
			return fmt.Errorf("rename points column: %w", err)
		}
		if err := convertLegacyResults(tx); err != nil {
			return fmt.Errorf("convert legacy results: %w", err)
		}
	}

	if err := tx.Commit(); err != nil {
		return err
	}

	_, err = db.Exec(`PRAGMA user_version = 1`)
	return err
}

// convertLegacyResults rewrites each non-null result from its old points value
// to the equivalent percentage using the scale of its test's running number.
func convertLegacyResults(tx *sql.Tx) error {
	rows, err := tx.Query(`
		SELECT res.id, res.percentage, t.running_number
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.percentage IS NOT NULL`)
	if err != nil {
		return err
	}
	defer rows.Close()

	var warnings []string
	for rows.Next() {
		var id int64
		var pts float64
		var testNum int
		if err := rows.Scan(&id, &pts, &testNum); err != nil {
			return err
		}

		divisor, ok := divisorForTest(testNum)
		if !ok {
			warnings = append(warnings, fmt.Sprintf(
				"test_result %d: test #%d has no known scale; left unconverted (points %v)", id, testNum, pts))
			continue
		}

		pct := pts * 100.0 / float64(divisor)
		if pct < 0 || pct > 100 {
			warnings = append(warnings, fmt.Sprintf(
				"test_result %d: converted to %.2f%%, outside 0-100 (was %v points on test #%d)", id, pct, pts, testNum))
		}

		if _, err := tx.Exec(`UPDATE test_results SET percentage = ? WHERE id = ?`, pct, id); err != nil {
			return err
		}
	}
	if err := rows.Err(); err != nil {
		return err
	}

	for _, w := range warnings {
		log.Printf("MIGRATION WARNING: %s", w)
	}
	return nil
}

// divisorForTest returns the points scale for a test's running number.
func divisorForTest(testNum int) (int, bool) {
	switch testNum {
	case 1, 2, 4, 5:
		return 60, true
	case 3, 6:
		return 30, true
	default:
		return 0, false
	}
}

// tableColumns returns the set of column names for a table.
func tableColumns(db *sql.DB, table string) (map[string]bool, error) {
	rows, err := db.Query(fmt.Sprintf(`PRAGMA table_info(%s)`, table))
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
