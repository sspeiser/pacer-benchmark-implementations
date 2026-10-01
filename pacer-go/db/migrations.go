package db

import (
	"database/sql"
	"fmt"
	"log"
)

// testScaleByNumber maps a test's sequence number (its position within its
// course, 1-indexed) to the maximum points the test was graded out of before
// scores were converted to percentages. Tests outside this range have no known
// historical scale.
var testScaleByNumber = map[int]float64{
	1: 60,
	2: 60,
	3: 30,
	4: 60,
	5: 60,
	6: 30,
}

// columnNames returns the column names of a table.
func columnNames(database *sql.DB, table string) (map[string]bool, error) {
	rows, err := database.Query(fmt.Sprintf("PRAGMA table_info(%s)", table))
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	names := make(map[string]bool)
	for rows.Next() {
		var cid int
		var name string
		var ctype string
		var notNull int
		var dflt *string
		var pk int
		if err := rows.Scan(&cid, &name, &ctype, &notNull, &dflt, &pk); err != nil {
			return nil, err
		}
		names[name] = true
	}
	return names, rows.Err()
}

// migratePointsToPercentage is a one-time historical migration: every existing
// test result's points value is converted to a 0-100 percentage by dividing by
// the scale of its test's sequence number and multiplying by 100.
//
//   - A result with no recorded score stays null.
//   - A result whose test number falls outside 1-6 has no known scale: it is
//     left unconverted and surfaced in a warning for manual review.
//   - A result that converts to a value outside 0-100 is stored as computed
//     (never clamped) and surfaced in a warning — it indicates the score was
//     never on the scale it claimed.
//
// The migration is idempotent: once the `percentage` column exists (either
// because this migration ran before, or because the schema was created with the
// new column) it does nothing.
func migratePointsToPercentage(database *sql.DB) error {
	cols, err := columnNames(database, "test_results")
	if err != nil {
		return fmt.Errorf("inspect test_results columns: %w", err)
	}
	if cols["percentage"] {
		// Already migrated (or a fresh database created with the new schema).
		return nil
	}
	if !cols["points"] {
		// No score column at all — nothing to convert.
		return nil
	}

	// Convert each non-null points value by its test's sequence-number scale.
	rows, err := database.Query(`
		SELECT res.id, res.points, t.running_number
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.points IS NOT NULL`)
	if err != nil {
		return fmt.Errorf("load legacy test results: %w", err)
	}
	defer rows.Close()

	type conversion struct {
		id        int64
		percentage float64
	}
	var updates []conversion
	for rows.Next() {
		var id int64
		var points float64
		var testNumber int
		if err := rows.Scan(&id, &points, &testNumber); err != nil {
			return fmt.Errorf("scan legacy test result: %w", err)
		}

		divisor, ok := testScaleByNumber[testNumber]
		if !ok {
			log.Printf("points->percentage: test result id %d belongs to test #%d which has no known scale; "+
				"left unconverted for manual review", id, testNumber)
			continue
		}

		pct := points * 100.0 / divisor
		if pct < 0 || pct > 100 {
			log.Printf("points->percentage: test result id %d converts to %.2f%% which is outside 0-100; "+
				"stored as-is for manual review", id, pct)
		}
		updates = append(updates, conversion{id: id, percentage: pct})
	}
	if err := rows.Err(); err != nil {
		return fmt.Errorf("iterate legacy test results: %w", err)
	}
	rows.Close()

	for _, u := range updates {
		if _, err := database.Exec(`UPDATE test_results SET points = ? WHERE id = ?`, u.percentage, u.id); err != nil {
			return fmt.Errorf("convert test result %d: %w", u.id, err)
		}
	}

	// Rename the column to reflect the new semantics.
	if _, err := database.Exec(`ALTER TABLE test_results RENAME COLUMN points TO percentage`); err != nil {
		return fmt.Errorf("rename points column: %w", err)
	}

	log.Printf("Migration applied: test results points -> percentage (%d rows converted).", len(updates))
	return nil
}
