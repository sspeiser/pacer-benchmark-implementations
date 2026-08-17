package db

import (
	"context"
	"database/sql"
	"log"
)

// oldScaleByTestNumber maps a test's running number (its position within the
// course) to the historical points scale it was graded out of.
var oldScaleByTestNumber = map[int]int{
	1: 60,
	2: 60,
	3: 30,
	4: 60,
	5: 60,
	6: 30,
}

// MigratePointsToPercentage is a one-time, idempotent migration that converts
// the unscaled integer "points" values in test_results into percentages.
//
// It is detected by the presence of the old "points" column, so it runs exactly
// once per database and is a no-op on already-migrated or freshly created
// databases (which have "percentage" from the start).
func MigratePointsToPercentage(ctx context.Context, database *sql.DB) error {
	// Detect whether the migration already happened.
	var hasPointsCol bool
	err := database.QueryRowContext(ctx, `
		SELECT COUNT(*) FROM pragma_table_info('test_results') WHERE name = 'points'`).
		Scan(&hasPointsCol)
	if err != nil {
		return err
	}
	if !hasPointsCol {
		return nil // already migrated (or new database)
	}

	if _, err := database.ExecContext(ctx,
		`ALTER TABLE test_results ADD COLUMN percentage REAL`); err != nil {
		return err
	}

	rows, err := database.QueryContext(ctx, `
		SELECT res.id, tr.id, t.running_number, res.points
		FROM test_results res
		JOIN test_registrations tr ON tr.id = res.test_registration_id
		JOIN tests t ON t.id = tr.test_id
		WHERE res.points IS NOT NULL`)
	if err != nil {
		return err
	}

	type rowData struct {
		resultID int64
		regID    int64
		testNum  int
		points   int64
	}
	var data []rowData
	for rows.Next() {
		var d rowData
		if err := rows.Scan(&d.resultID, &d.regID, &d.testNum, &d.points); err != nil {
			rows.Close()
			return err
		}
		data = append(data, d)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	if err := rows.Close(); err != nil {
		return err
	}

	for _, d := range data {
		scale, known := oldScaleByTestNumber[d.testNum]
		if !known {
			log.Printf("migration warning: test result %d (registration %d, test #%d) has no known scale, left unconverted for manual review",
				d.resultID, d.regID, d.testNum)
			// Preserve the raw value (unconverted) for review by hand.
			if _, err := database.ExecContext(ctx,
				`UPDATE test_results SET percentage = points WHERE id = ?`, d.resultID); err != nil {
				return err
			}
			continue
		}
		converted := float64(d.points) * 100.0 / float64(scale)
		if converted < 0 || converted > 100 {
			log.Printf("migration warning: test result %d (registration %d, test #%d) converts to %v, outside 0-100; stored as-is, not clamped",
				d.resultID, d.regID, d.testNum, converted)
		}
		if _, err := database.ExecContext(ctx,
			`UPDATE test_results SET percentage = ? WHERE id = ?`, converted, d.resultID); err != nil {
			return err
		}
	}

	if _, err := database.ExecContext(ctx,
		`ALTER TABLE test_results DROP COLUMN points`); err != nil {
		return err
	}

	log.Printf("Migrated test_results points to percentage")
	return nil
}
