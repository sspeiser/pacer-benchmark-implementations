package db

import (
	"context"
	"database/sql"
	"log"
	"time"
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

// MigrateCourseRunIdentity gives every course run its identity attributes
// (semester, study program, course level, assigned instructor) and status.
//
// It is detected by the presence of the new columns, so it runs exactly once
// per database and is a no-op on already-migrated or freshly created
// databases (which carry the columns from schema.sql). It works on a
// database that already holds data in the old shape: every pre-existing run
// gets a status derived purely from its dates — COMPLETED if its offering
// period has already ended (end date before today, Europe/Berlin), ACTIVE
// otherwise — while the four identity attributes are left unset (Needs
// review) for a person to complete through the edit form. No title is
// rewritten, and no enrollment, registration, result or participant is
// touched at all.
func MigrateCourseRunIdentity(ctx context.Context, database *sql.DB) error {
	// Detect whether the migration already happened.
	hasNewCols := 0
	if err := database.QueryRowContext(ctx,
		`SELECT COUNT(*) FROM pragma_table_info('course_runs') WHERE name IN ('semester','study_program','course_level','instructor_id','status')`).
		Scan(&hasNewCols); err != nil {
		return err
	}
	if hasNewCols == 5 {
		return nil // already migrated (or new database)
	}

	for _, stmt := range []string{
		`ALTER TABLE course_runs ADD COLUMN semester TEXT`,
		`ALTER TABLE course_runs ADD COLUMN study_program TEXT`,
		`ALTER TABLE course_runs ADD COLUMN course_level TEXT`,
		`ALTER TABLE course_runs ADD COLUMN instructor_id INTEGER REFERENCES users(id)`,
		`ALTER TABLE course_runs ADD COLUMN status TEXT`,
	} {
		if _, err := database.ExecContext(ctx, stmt); err != nil {
			return err
		}
	}

	// Fill in the status for pre-existing runs, deriving it only from the
	// run's existing end date.
	berlin, err := time.LoadLocation("Europe/Berlin")
	if err != nil {
		berlin = time.UTC
	}
	today := time.Now().In(berlin).Format("2006-01-02")

	rows, err := database.QueryContext(ctx, `SELECT id, end_date FROM course_runs WHERE status IS NULL OR status = ''`)
	if err != nil {
		return err
	}
	type pendingRun struct {
		id      int64
		endDate string
	}
	var pending []pendingRun
	for rows.Next() {
		var p pendingRun
		if err := rows.Scan(&p.id, &p.endDate); err != nil {
			rows.Close()
			return err
		}
		pending = append(pending, p)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	if err := rows.Close(); err != nil {
		return err
	}

	for _, p := range pending {
		status := "ACTIVE"
		if p.endDate < today {
			status = "COMPLETED"
		}
		if _, err := database.ExecContext(ctx,
			`UPDATE course_runs SET status = ? WHERE id = ? AND (status IS NULL OR status = '')`,
			status, p.id); err != nil {
			return err
		}
	}

	if len(pending) > 0 {
		log.Printf("Migrated course_runs identity columns; assigned status to %d pre-existing run(s)", len(pending))
	}
	return nil
}
