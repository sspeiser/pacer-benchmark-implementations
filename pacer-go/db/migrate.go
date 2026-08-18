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

// MigrateCourseRunIdentity brings pre-existing course runs into the new shape
// with identity attributes (semester, study program, course level, instructor)
// and a status. It is detected by the absence of the new columns, so it runs
// exactly once per database and is a no-op on already-migrated or freshly
// created databases (which have the columns from the start).
//
// It assigns every pre-existing run a status of "completed" if its scheduled
// offering period has already ended, otherwise "active" — a pure function of
// the run's existing start and end dates. The four identity attributes are
// left unset; they are entered later through the UI. No recorded result,
// registration, enrollment or participant is touched.
func MigrateCourseRunIdentity(ctx context.Context, database *sql.DB) error {
	var hasStatus, hasSemester bool
	if err := database.QueryRowContext(ctx,
		`SELECT COUNT(*) FROM pragma_table_info('course_runs') WHERE name = 'status'`).Scan(&hasStatus); err != nil {
		return err
	}
	if err := database.QueryRowContext(ctx,
		`SELECT COUNT(*) FROM pragma_table_info('course_runs') WHERE name = 'semester'`).Scan(&hasSemester); err != nil {
		return err
	}
	if hasStatus && hasSemester {
		return nil // already migrated (or new database)
	}

	adds := []struct{ name, def string }{
		{"semester", `TEXT NOT NULL DEFAULT ''`},
		{"study_program", `TEXT NOT NULL DEFAULT ''`},
		{"course_level", `TEXT NOT NULL DEFAULT ''`},
		{"instructor_id", `INTEGER`},
		{"status", `TEXT NOT NULL DEFAULT 'active'`},
	}
	for _, col := range adds {
		var have int
		if err := database.QueryRowContext(ctx,
			`SELECT COUNT(*) FROM pragma_table_info('course_runs') WHERE name = ?`, col.name).Scan(&have); err != nil {
			return err
		}
		if have == 0 {
			if _, err := database.ExecContext(ctx,
				`ALTER TABLE course_runs ADD COLUMN `+col.name+" "+col.def); err != nil {
				return err
			}
		}
	}

	// Backfill the status exactly once — only for databases that had no
	// status column at all, so later edits are never overwritten on
	// re-run. Purely derived from the run's existing dates.
	if !hasStatus {
		if _, err := database.ExecContext(ctx, `
			UPDATE course_runs
			SET status = CASE WHEN end_date < date('now') THEN 'completed' ELSE 'active' END`); err != nil {
			return err
		}
	}

	log.Printf("Migrated course runs to identity-bearing shape")
	return nil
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
