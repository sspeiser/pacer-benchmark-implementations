package db

import (
	"context"
	"database/sql"
	"log"
	"strings"
)

// testDivisors maps a test's running number (position within its course) to
// the historical points scale. Tests 1, 2, 4 and 5 were graded out of 60;
// tests 3 and 6 out of 30.
var testDivisors = map[int]int{1: 60, 2: 60, 3: 30, 4: 60, 5: 60, 6: 30}

// MigratePointsToPercentages converts the legacy unscaled `points` column of
// test_results into a 0-100 percentage. It is safe to run against a database
// that already holds results in the old shape, and is idempotent: once the
// `points` column is gone the migration is a no-op.
func MigratePointsToPercentages(ctx context.Context, db *sql.DB) error {
	hasPoints, hasPercentage, err := testResultColumns(ctx, db)
	if err != nil {
		return err
	}
	if !hasPoints || hasPercentage {
		return nil
	}

	if _, err := db.ExecContext(ctx, `ALTER TABLE test_results ADD COLUMN percentage REAL`); err != nil {
		return err
	}

	rows, err := db.QueryContext(ctx, `
		SELECT tr.id, tr.points, tests.running_number, u.first_name, u.last_name
		FROM test_results tr
		JOIN test_registrations reg ON reg.id = tr.test_registration_id
		LEFT JOIN tests ON tests.id = reg.test_id
		LEFT JOIN users u ON u.id = reg.user_id
		WHERE tr.points IS NOT NULL`)
	if err != nil {
		return err
	}
	defer rows.Close()

	type conversion struct {
		id          int64
		percentage  float64
		unconverted bool
	}
	var items []conversion
	for rows.Next() {
		var id int64
		var points int
		var runningNumber sql.NullInt64
		var firstName, lastName sql.NullString
		if err := rows.Scan(&id, &points, &runningNumber, &firstName, &lastName); err != nil {
			return err
		}
		name := strings.TrimSpace(firstName.String + " " + lastName.String)
		div, ok := testDivisors[int(runningNumber.Int64)]
		if !ok {
			// No known scale: leave the raw value in place for manual review.
			log.Printf("WARNING: test result id %d (%s): test number %d has no known points scale; left unconverted",
				id, name, runningNumber.Int64)
			items = append(items, conversion{id: id, unconverted: true})
			continue
		}
		pct := float64(points) * 100.0 / float64(div)
		if pct < 0 || pct > 100 {
			// Do not clamp: the score was never on the scale it claims. Store
			// what the formula gives and surface it.
			log.Printf("WARNING: test result id %d (%s): %d points on test %d converts to %v%%, outside 0-100; storing as-is",
				id, name, points, runningNumber.Int64, pct)
		}
		items = append(items, conversion{id: id, percentage: pct})
	}
	if err := rows.Err(); err != nil {
		return err
	}

	for _, item := range items {
		if item.unconverted {
			if _, err := db.ExecContext(ctx,
				`UPDATE test_results SET percentage = points WHERE id = ?`, item.id); err != nil {
				return err
			}
			continue
		}
		if _, err := db.ExecContext(ctx,
			`UPDATE test_results SET percentage = ? WHERE id = ?`, item.percentage, item.id); err != nil {
			return err
		}
	}

	if _, err := db.ExecContext(ctx, `ALTER TABLE test_results DROP COLUMN points`); err != nil {
		return err
	}

	log.Printf("Migrated test_results points to percentage")
	return nil
}

// testResultColumns reports which of the legacy/new score columns exist on
// test_results.
func testResultColumns(ctx context.Context, db *sql.DB) (hasPoints bool, hasPercentage bool, err error) {
	rows, err := db.QueryContext(ctx, `PRAGMA table_info(test_results)`)
	if err != nil {
		return false, false, err
	}
	defer rows.Close()
	for rows.Next() {
		var cid int
		var name, ctype, dflt sql.NullString
		var notnull, pk int
		if err := rows.Scan(&cid, &name, &ctype, &notnull, &dflt, &pk); err != nil {
			return false, false, err
		}
		switch name.String {
		case "points":
			hasPoints = true
		case "percentage":
			hasPercentage = true
		}
	}
	return hasPoints, hasPercentage, rows.Err()
}
